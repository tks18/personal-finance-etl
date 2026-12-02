"""Vault foundation tests covering Settings, discovery, identity, period, schema v4, and repository."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from personal_finance_etl.application.vault import (
    derive_document_id,
    derive_payload_id,
    derive_period,
    normalize_relative_path,
)
from personal_finance_etl.config.settings import (
    DocumentPeriodSettings,
    DocumentSourceSettings,
    DocumentsSettings,
    Settings,
)
from personal_finance_etl.infrastructure.control_plane.facade import ControlPlane
from personal_finance_etl.infrastructure.control_plane.schema import REQUIRED_SCHEMA_COLUMNS
from personal_finance_etl.infrastructure.filesystem.discovery import discover_files
from personal_finance_etl.infrastructure.providers.files.locator import categorize_statement_files


def test_legacy_settings_loads_with_default_documents(tmp_path: Path) -> None:
    toml_path = tmp_path / "legacy.toml"
    toml_path.write_text("[database]\ntarget_db_base_path = 'D:/Data'\n", encoding="utf-8")
    cfg = Settings.from_toml(toml_path)
    assert cfg.documents.enabled is False
    assert cfg.documents.sources == []


def test_document_settings_toml_round_trip(tmp_path: Path) -> None:
    toml_path = tmp_path / "vault.toml"
    toml_path.write_text(
        """
[documents]
enabled = true

[[documents.sources]]
id = "  HDFC_Statements "
name = "HDFC Bank"
path = "D:/Finance/HDFC"
category = "Alien Finance"
type = "Martian Tax Certificate"
recursive = false
extensions = [".PDF", "pdf", "CSV"]

[documents.sources.metadata]
institution = "HDFC"
year_count = 2
active = true

[documents.sources.period]
kind = "month"
source = "path"
pattern = "{year}/{month}"
""",
        encoding="utf-8",
    )
    cfg = Settings.from_toml(toml_path)
    assert cfg.documents.enabled is True
    assert len(cfg.documents.sources) == 1
    src = cfg.documents.sources[0]
    assert src.id == "hdfc_statements"
    assert src.category == "Alien Finance"
    assert src.type == "Martian Tax Certificate"
    assert src.extensions == ["pdf", "csv"]
    assert src.metadata == {"institution": "HDFC", "year_count": 2, "active": True}
    assert src.period is not None
    assert src.period.kind == "month"


def test_duplicate_source_ids_rejected() -> None:
    with pytest.raises(ValidationError, match="Duplicate document source id"):
        DocumentsSettings(
            enabled=True,
            sources=[
                DocumentSourceSettings(id="src1", path="D:/a", category="Cat", type="Type"),
                DocumentSourceSettings(id="SRC1", path="D:/b", category="Cat", type="Type"),
            ],
        )


def test_discover_files_recursive_and_non_recursive(tmp_path: Path) -> None:
    (tmp_path / "a.pdf").write_bytes(b"a")
    (tmp_path / "~lock.pdf").write_bytes(b"lock")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "b.PDF").write_bytes(b"b")
    (sub / "c.txt").write_text("c", encoding="utf-8")

    rec = discover_files(tmp_path, recursive=True, extensions=["pdf"])
    assert len(rec) == 2
    assert all(p.endswith(("a.pdf", "b.PDF")) for p in rec)

    non_rec = discover_files(tmp_path, recursive=False, extensions=["pdf"])
    assert len(non_rec) == 1
    assert non_rec[0].endswith("a.pdf")


def test_categorize_statement_files_regression_unchanged(tmp_path: Path) -> None:
    from personal_finance_etl.config.settings import StatementPatternsSettings

    patterns = StatementPatternsSettings(
        stock_pl="stock_pl",
        mf_holdings="mf_holdings",
        stock_orders="stock_orders",
        mf_orders="mf_orders",
        us_stock_transactions=[],
    )
    (tmp_path / "stock_pl_2025.xlsx").write_bytes(b"1")
    (tmp_path / "mf_holdings.xlsx").write_bytes(b"2")
    (tmp_path / "stock_orders.xlsx").write_bytes(b"3")
    (tmp_path / "mf_orders.xlsx").write_bytes(b"4")
    (tmp_path / "~temp_stock_pl.xlsx").write_bytes(b"5")
    (tmp_path / "ignore.pdf").write_bytes(b"6")

    res = categorize_statement_files(str(tmp_path), strict=True, patterns=patterns)
    assert len(res["stock_pl"]) == 1
    assert len(res["mf_holdings"]) == 1
    assert len(res["stock_orders"]) == 1
    assert len(res["mf_orders"]) == 1
    assert res["us_stock_transactions"] == []


def test_document_identity_and_payload_hash(tmp_path: Path) -> None:
    root1 = tmp_path / "root1"
    root2 = tmp_path / "root2"
    (root1 / "2025").mkdir(parents=True)
    (root2 / "2025").mkdir(parents=True)
    f1 = root1 / "2025" / "stmt.pdf"
    f2 = root2 / "2025" / "stmt.pdf"
    f1.write_bytes(b"hello vault")
    f2.write_bytes(b"hello vault")

    rel1 = normalize_relative_path(f1, root1)
    rel2 = normalize_relative_path(f2, root2)
    assert rel1 == "2025/stmt.pdf"
    assert derive_document_id("src_a", rel1) == derive_document_id("src_a", rel2)
    assert derive_document_id("src_a", rel1) != derive_document_id("src_b", rel1)
    assert derive_payload_id(f1) == derive_payload_id(f2)


def test_period_derivation_all_v1_kinds() -> None:
    assert derive_period(
        DocumentPeriodSettings(kind="single_date", source="filename", pattern="stmt_{date}.pdf"),
        "stmt_2025-04-15.pdf",
        "stmt_2025-04-15.pdf",
    ).document_date == "2025-04-15"

    month_p = derive_period(
        DocumentPeriodSettings(kind="month", source="path", pattern="{year}/{month}"),
        "2025/04/stmt.pdf",
        "stmt.pdf",
    )
    assert (month_p.period_start, month_p.period_end, month_p.calendar_year) == (
        "2025-04-01",
        "2025-04-30",
        2025,
    )

    fy_p = derive_period(
        DocumentPeriodSettings(kind="financial_year", source="filename", pattern="Form16_{financial_year}"),
        "Form16_2024-25.pdf",
        "Form16_2024-25.pdf",
    )
    assert (fy_p.financial_year, fy_p.period_start, fy_p.period_end) == (
        "2024-25",
        "2024-04-01",
        "2025-03-31",
    )

    ay_p = derive_period(
        DocumentPeriodSettings(kind="assessment_year", source="fixed", fixed_value="2025-26"),
        "itr.pdf",
        "itr.pdf",
    )
    assert ay_p.assessment_year == "2025-26"

    non_match = derive_period(
        DocumentPeriodSettings(kind="calendar_year", source="filename", pattern="yr_{year}"),
        "no_year.pdf",
        "no_year.pdf",
    )
    assert non_match.calendar_year is None


def test_v3_to_v4_migration_preserves_rows_and_validates_schema(tmp_path: Path) -> None:
    db_file = tmp_path / "Raw_Documents.sqlite"
    conn = sqlite3.connect(db_file)
    conn.execute(
        """
        CREATE TABLE cp_runs (
            run_id TEXT PRIMARY KEY,
            started_at TIMESTAMP NOT NULL,
            finished_at TIMESTAMP,
            status TEXT,
            commit_state TEXT NOT NULL DEFAULT 'NOT_STARTED',
            application_version TEXT,
            schema_version TEXT,
            settings_snapshot_id TEXT,
            rules_snapshot_id TEXT,
            execution_log TEXT
        )
        """
    )
    conn.execute(
        "INSERT INTO cp_runs (run_id, started_at, status, commit_state) VALUES ('r1', '2025-01-01T00:00:00', 'SUCCESS', 'FULLY_COMMITTED')"
    )
    conn.commit()
    conn.close()

    cp = ControlPlane(str(tmp_path))
    cp.open()
    cp.db.ensure_schema()
    try:
        row = cp.db.conn.execute("SELECT run_kind FROM cp_runs WHERE run_id = 'r1'").fetchone()
        assert row is not None and row[0] == "ANALYTICAL"
        for table in (
            "cp_vault_runs",
            "cp_vault_run_failures",
            "cp_documents",
            "cp_document_metadata",
            "cp_document_payloads",
        ):
            cols = {str(r[1]) for r in cp.db.conn.execute(f"PRAGMA table_info({table})").fetchall()}
            assert REQUIRED_SCHEMA_COLUMNS[table].issubset(cols)
    finally:
        cp.close()


def test_document_repository_and_stale_recovery(tmp_path: Path) -> None:
    cp = ControlPlane(str(tmp_path))
    cp.open()
    cp.db.ensure_schema()
    try:
        run_id = cp.documents.start_vault_run(cfg_json='{"documents": {"enabled": true}}')
        payload = b"pdf-bytes"
        pid = "sha256_payload_1"
        assert cp.documents.insert_payload_if_absent(pid, pid, len(payload), payload, "2026-01-01T00:00:00") is True
        assert cp.documents.insert_payload_if_absent(pid, pid, len(payload), payload, "2026-01-01T00:00:00") is False

        for idx, doc_id in enumerate(("doc1", "doc2")):
            cp.documents.upsert_document_with_metadata(
                document_id=doc_id,
                source_id="hdfc",
                category="Banking",
                document_type="Statement",
                file_name=f"s{idx}.pdf",
                relative_path=f"2026/s{idx}.pdf",
                extension="pdf",
                mime_type="application/pdf",
                file_size_bytes=len(payload),
                file_mtime_ns=123456,
                sha256=pid,
                payload_id=pid,
                document_date=None,
                period_start="2026-01-01",
                period_end="2026-01-31",
                calendar_year=2026,
                financial_year="2025-26",
                assessment_year=None,
                run_id=run_id,
                observed_at="2026-01-01T00:00:00",
                metadata={"bank": "HDFC", "count": 1, "active": True},
            )

        listed = cp.documents.list_documents_for_source("hdfc")
        assert len(listed) == 2
        assert "file_bytes" not in listed[0]
        assert cp.documents.get_document_metadata("doc1") == {
            "bank": ("HDFC", "text"),
            "count": ("1", "integer"),
            "active": ("true", "boolean"),
        }

        # Stale Vault run must recover in cp_vault_runs without touching cp_runs
        cp.documents.recover_stale_vault_runs()
        summary = cp.documents.get_latest_vault_run_summary()
        assert summary is not None
        assert summary["run_id"] == run_id
        assert summary["outcome"] == "FAILED"
        assert cp.db.conn.execute("SELECT COUNT(*) FROM cp_runs").fetchone()[0] == 0
    finally:
        cp.close()

