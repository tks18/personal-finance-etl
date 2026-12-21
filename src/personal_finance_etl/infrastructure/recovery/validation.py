"""Shared PFETL candidate validation helpers for backup and restore workflows.

Owns
----
- Zero-length member and file rejection prior to opening database engines.
- SQLite control-plane integrity, schema anchor, and recovery-state verification.
- DuckDB warehouse schema anchor and publication-identity verification.
- Cross-store pair coherence checks (rejecting mixed-run or unresolved pairs).

Does not own
-------------
- Zip extraction or atomic filesystem swap mechanics (owned by restore.py / backup.py).
- Pipeline run orchestration (owned by application.pipeline).
"""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass

import duckdb

__all__ = [
    "DuckdbCandidateInfo",
    "PairValidationResult",
    "SqliteCandidateInfo",
    "validate_candidate_pair",
    "validate_duckdb_candidate",
    "validate_non_empty_pair",
    "validate_pair_coherence",
    "validate_sqlite_candidate",
]

REQUIRED_SQLITE_ANCHOR_TABLES: frozenset[str] = frozenset(
    {"cp_runs", "cp_file_registry", "cp_artifact_run_events"}
)
REQUIRED_DUCKDB_SCHEMAS: frozenset[str] = frozenset({"bronze", "silver", "gold", "meta"})
REQUIRED_DUCKDB_META_ANCHORS: frozenset[str] = frozenset(
    {"m_file_registry", "m_table_row_counts", "m_data_contracts"}
)


@dataclass(frozen=True)
class SqliteCandidateInfo:
    """Validation summary extracted from a staged SQLite control-plane copy."""

    known_run_ids: frozenset[str]
    latest_committed_run_id: str | None
    recovery_required_run_ids: tuple[str, ...]
    has_commit_state_column: bool


@dataclass(frozen=True)
class DuckdbCandidateInfo:
    """Validation summary extracted from a staged DuckDB warehouse copy."""

    published_run_ids: frozenset[str]
    latest_published_run_id: str | None
    is_legacy_identity: bool


@dataclass(frozen=True)
class PairValidationResult:
    """Combined validation summary for a coordinated SQLite + DuckDB pair."""

    sqlite: SqliteCandidateInfo
    duckdb: DuckdbCandidateInfo


def validate_non_empty_pair(sqlite_path: str, duckdb_path: str) -> None:
    """Reject missing or zero-length database files before opening either engine."""
    for label, path in (("SQLite", sqlite_path), ("DuckDB", duckdb_path)):
        if not os.path.isfile(path):
            raise ValueError(f"Invalid snapshot: missing {label} database file '{path}'.")
        if os.path.getsize(path) == 0:
            raise ValueError(
                f"Invalid snapshot: {label} database file '{os.path.basename(path)}' is zero bytes."
            )


def validate_sqlite_candidate(sqlite_path: str) -> SqliteCandidateInfo:
    """Verify structural integrity and PFETL control-plane schema anchors on a SQLite copy."""
    if not os.path.isfile(sqlite_path) or os.path.getsize(sqlite_path) == 0:
        raise ValueError("Invalid snapshot: SQLite candidate file is missing or zero bytes.")

    connection = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    try:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()
        if not integrity or integrity[0] != "ok":
            raise ValueError(f"Snapshot SQLite integrity check failed: {integrity!r}")

        tables = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        missing_tables = REQUIRED_SQLITE_ANCHOR_TABLES - tables
        if missing_tables:
            raise ValueError(
                "Invalid PFETL SQLite control plane: missing required table(s): "
                f"{', '.join(sorted(missing_tables))}."
            )

        run_cols = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(cp_runs)").fetchall()
        }
        if not {"run_id", "status"}.issubset(run_cols):
            raise ValueError(
                "Invalid PFETL SQLite control plane: cp_runs missing required columns."
            )
        has_commit_state = "commit_state" in run_cols

        fk_violations = connection.execute("PRAGMA foreign_key_check").fetchmany(5)
        if fk_violations:
            raise ValueError(
                f"Invalid PFETL SQLite control plane: foreign-key violations found: {fk_violations!r}"
            )

        known_rows = connection.execute("SELECT run_id FROM cp_runs").fetchall()
        known_run_ids = frozenset(str(r[0]) for r in known_rows if r[0] is not None)

        rec_rows = connection.execute(
            "SELECT run_id FROM cp_runs WHERE UPPER(status) = 'RECOVERY_REQUIRED' ORDER BY started_at"
        ).fetchall()
        recovery_required = tuple(str(r[0]) for r in rec_rows if r[0] is not None)

        latest_row = connection.execute(
            "SELECT run_id FROM cp_runs WHERE UPPER(status) = 'SUCCESS' ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
        latest_committed = str(latest_row[0]) if latest_row and latest_row[0] is not None else None

        return SqliteCandidateInfo(
            known_run_ids=known_run_ids,
            latest_committed_run_id=latest_committed,
            recovery_required_run_ids=recovery_required,
            has_commit_state_column=has_commit_state,
        )
    finally:
        connection.close()


def validate_duckdb_candidate(
    duckdb_path: str,
    *,
    checkpoint: bool = True,
) -> DuckdbCandidateInfo:
    """Verify PFETL DuckDB schemas, meta anchors, and publication identity on a staged copy."""
    if not os.path.isfile(duckdb_path) or os.path.getsize(duckdb_path) == 0:
        raise ValueError("Invalid snapshot: DuckDB candidate file is missing or zero bytes.")

    connection = duckdb.connect(duckdb_path, read_only=True)
    try:
        schemas = {
            str(r[0]).lower()
            for r in connection.execute(
                "SELECT schema_name FROM information_schema.schemata"
            ).fetchall()
        }
        missing_schemas = REQUIRED_DUCKDB_SCHEMAS - schemas
        if missing_schemas:
            raise ValueError(
                "Invalid PFETL DuckDB warehouse: missing required schema(s): "
                f"{', '.join(sorted(missing_schemas))}."
            )

        meta_tables = {
            str(r[0]).lower()
            for r in connection.execute(
                "SELECT table_name FROM information_schema.tables WHERE lower(table_schema) = 'meta'"
            ).fetchall()
        }
        missing_anchors = REQUIRED_DUCKDB_META_ANCHORS - meta_tables
        if missing_anchors:
            raise ValueError(
                "Invalid PFETL DuckDB warehouse: missing meta anchor table(s): "
                f"{', '.join(sorted(missing_anchors))}."
            )

        pub_ids: frozenset[str] = frozenset()
        latest_pub: str | None = None
        is_legacy = True
        if "m_publication_state" in meta_tables:
            pub_rows = connection.execute(
                "SELECT run_id FROM meta.m_Publication_State "
                "WHERE UPPER(status) = 'COMMITTED' ORDER BY published_at DESC"
            ).fetchall()
            pub_ids = frozenset(str(r[0]) for r in pub_rows if r[0] is not None)
            latest_pub = str(pub_rows[0][0]) if pub_rows and pub_rows[0][0] is not None else None
            is_legacy = False
    finally:
        connection.close()

    if checkpoint:
        rw_conn = duckdb.connect(duckdb_path)
        try:
            rw_conn.execute("CHECKPOINT")
        finally:
            rw_conn.close()

    return DuckdbCandidateInfo(
        published_run_ids=pub_ids,
        latest_published_run_id=latest_pub,
        is_legacy_identity=is_legacy,
    )


def validate_pair_coherence(
    sqlite_info: SqliteCandidateInfo,
    duckdb_info: DuckdbCandidateInfo,
    *,
    reject_recovery_required: bool = True,
    allow_legacy: bool = True,
) -> None:
    """Validate that SQLite control-plane state and DuckDB publication identity agree."""
    if reject_recovery_required and sqlite_info.recovery_required_run_ids:
        raise ValueError(
            "Invalid PFETL snapshot pair: control plane has unresolved RECOVERY_REQUIRED run(s): "
            f"{', '.join(sqlite_info.recovery_required_run_ids)}."
        )

    if duckdb_info.is_legacy_identity and not allow_legacy:
        raise ValueError(
            "Snapshot DuckDB archive lacks durable meta.m_Publication_State identity; "
            "automatic replacement is blocked."
        )

    if (
        duckdb_info.latest_published_run_id is not None
        and duckdb_info.latest_published_run_id not in sqlite_info.known_run_ids
    ):
        raise ValueError(
            "Mixed-run snapshot pair rejected: DuckDB latest publication run_id "
            f"'{duckdb_info.latest_published_run_id}' does not exist in SQLite cp_runs."
        )


def validate_candidate_pair(
    sqlite_path: str,
    duckdb_path: str,
    *,
    checkpoint: bool = True,
    reject_recovery_required: bool = True,
    allow_legacy: bool = True,
) -> PairValidationResult:
    """Run complete integrity, schema, and coherence validation against a staged database pair."""
    validate_non_empty_pair(sqlite_path, duckdb_path)
    sqlite_info = validate_sqlite_candidate(sqlite_path)
    duckdb_info = validate_duckdb_candidate(duckdb_path, checkpoint=checkpoint)
    validate_pair_coherence(
        sqlite_info,
        duckdb_info,
        reject_recovery_required=reject_recovery_required,
        allow_legacy=allow_legacy,
    )
    return PairValidationResult(sqlite=sqlite_info, duckdb=duckdb_info)
