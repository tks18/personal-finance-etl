"""End-to-end Vault synchronization, CLI, locking, and observability tests."""

from __future__ import annotations

import os
from pathlib import Path

from personal_finance_etl.application.vault import VaultSyncService
from personal_finance_etl.bootstrap.container import ServiceContainer
from personal_finance_etl.config.settings import (
    DatabaseSettings,
    DocumentPeriodSettings,
    DocumentSourceSettings,
    DocumentsSettings,
    Settings,
)
from personal_finance_etl.contracts.observability import EventCode, ObservabilityEvent
from personal_finance_etl.infrastructure.control_plane.facade import ControlPlane
from personal_finance_etl.infrastructure.observability.emitter import ObservabilityEmitter
from personal_finance_etl.presentation.launcher import build_argument_parser


def _make_settings(tmp_path: Path, *, enabled: bool = True, sources: list[DocumentSourceSettings] | None = None) -> Settings:
    db_dir = tmp_path / "db"
    db_dir.mkdir(exist_ok=True)
    return Settings(
        database=DatabaseSettings(target_db_base_path=str(db_dir)),
        documents=DocumentsSettings(enabled=enabled, sources=sources or []),
    )


def test_disabled_vault_is_noop(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path, enabled=False)
    svc = VaultSyncService(cfg)
    res = svc.sync()
    assert res.enabled is False
    assert res.outcome == "SKIPPED"
    assert svc.get_status().enabled is False


def test_empty_enabled_source_succeeds(tmp_path: Path) -> None:
    src_dir = tmp_path / "empty_src"
    src_dir.mkdir()
    cfg = _make_settings(
        tmp_path,
        sources=[
            DocumentSourceSettings(
                id="empty_src",
                path=str(src_dir),
                category="Banking",
                type="Statement",
                extensions=["pdf"],
            )
        ],
    )
    res = VaultSyncService(cfg).sync()
    assert res.outcome == "SUCCESS"
    assert res.documents_discovered == 0
    assert res.sources_succeeded == 1


def test_incremental_sync_fast_path_dedup_change_and_missing(tmp_path: Path) -> None:
    src_a = tmp_path / "src_a"
    src_b = tmp_path / "src_b"
    (src_a / "2025" / "04").mkdir(parents=True)
    src_b.mkdir()
    f1 = src_a / "2025" / "04" / "stmt.pdf"
    f2 = src_b / "copy.pdf"
    f1.write_bytes(b"same-bytes-123")
    f2.write_bytes(b"same-bytes-123")

    cfg = _make_settings(
        tmp_path,
        sources=[
            DocumentSourceSettings(
                id="src_a",
                path=str(src_a),
                category="Alien Finance",
                type="Martian Tax Certificate",
                extensions=["pdf"],
                metadata={"planet": "Mars"},
                period=DocumentPeriodSettings(kind="month", source="path", pattern="{year}/{month}"),
            ),
            DocumentSourceSettings(
                id="src_b",
                path=str(src_b),
                category="Banking",
                type="Statement",
                extensions=["pdf"],
            ),
        ],
    )

    class _ListSink:
        def __init__(self, target: list[ObservabilityEvent]) -> None:
            self._target = target

        def emit(self, event: ObservabilityEvent) -> None:
            self._target.append(event)

        def flush(self) -> None:
            pass

    events: list[ObservabilityEvent] = []
    emitter = ObservabilityEmitter()
    emitter.register_sink(_ListSink(events))

    # 1. First sync stores 2 documents and 1 deduplicated payload
    res1 = VaultSyncService(cfg, emitter=emitter).sync()
    assert res1.outcome == "SUCCESS"
    assert res1.new == 2
    assert res1.payloads_stored == 1

    # 2. Second identical sync uses unchanged fast path without per-unchanged-file events
    events.clear()
    res2 = VaultSyncService(cfg, emitter=emitter).sync()
    assert res2.unchanged == 2
    assert res2.new == 0
    assert not any(e.event_code == EventCode.VAULT_DOCUMENT_STORED for e in events)

    # 3. mtime change with identical bytes reuses payload
    os.utime(f1, (f1.stat().st_atime, f1.stat().st_mtime + 10))
    res3 = VaultSyncService(cfg, emitter=emitter).sync()
    assert res3.unchanged == 2
    assert res3.payloads_stored == 0

    # 4. Byte change updates logical document to new payload
    f1.write_bytes(b"updated-bytes-456")
    res4 = VaultSyncService(cfg, emitter=emitter).sync()
    assert res4.changed == 1
    assert res4.payloads_stored == 1

    # 5. Removed file becomes MISSING, returned file becomes ACTIVE
    f2.unlink()
    res5 = VaultSyncService(cfg, emitter=emitter).sync()
    assert res5.missing == 1
    f2.write_bytes(b"same-bytes-123")
    res6 = VaultSyncService(cfg, emitter=emitter).sync()
    assert res6.unchanged == 2

    # 6. Verify cp_runs is untouched and cp_vault_runs has the runs
    cp = ControlPlane(cfg.database.target_db_base_path, cfg.database.raw_document_store_name)
    cp.open()
    try:
        assert cp.db.conn.execute("SELECT COUNT(*) FROM cp_runs").fetchone()[0] == 0
        assert cp.db.conn.execute("SELECT COUNT(*) FROM cp_vault_runs").fetchone()[0] == 6
        assert cp.db.conn.execute("SELECT COUNT(*) FROM cp_settings_snapshots").fetchone()[0] >= 1
    finally:
        cp.close()


def test_partial_and_missing_source_safety(tmp_path: Path) -> None:
    good_dir = tmp_path / "good"
    good_dir.mkdir()
    (good_dir / "doc.pdf").write_bytes(b"ok")
    missing_dir = tmp_path / "does_not_exist"

    cfg = _make_settings(
        tmp_path,
        sources=[
            DocumentSourceSettings(id="good", path=str(good_dir), category="Cat", type="Type", extensions=["pdf"]),
            DocumentSourceSettings(id="bad", path=str(missing_dir), category="Cat", type="Type", extensions=["pdf"]),
        ],
    )
    res = VaultSyncService(cfg).sync()
    assert res.outcome == "PARTIAL"
    assert res.sources_succeeded == 1
    assert res.sources_failed == 1
    assert res.new == 1

    # Only bad source -> FAILED
    cfg_fail = _make_settings(
        tmp_path,
        sources=[
            DocumentSourceSettings(id="bad", path=str(missing_dir), category="Cat", type="Type", extensions=["pdf"]),
        ],
    )
    res_fail = VaultSyncService(cfg_fail).sync()
    assert res_fail.outcome == "FAILED"


def test_lock_collision_blocks_vault_sync(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    cfg = _make_settings(
        tmp_path,
        sources=[DocumentSourceSettings(id="s1", path=str(src_dir), category="Cat", type="Type")],
    )
    cp = ControlPlane(cfg.database.target_db_base_path, cfg.database.raw_document_store_name)
    cp.open()
    try:
        res = VaultSyncService(cfg).sync()
        assert res.outcome == "FAILED"
        assert res.error_message is not None and "running" in res.error_message.lower()
    finally:
        cp.close()


def test_cli_parser_and_facade_status(tmp_path: Path) -> None:
    parser = build_argument_parser()
    args_sync = parser.parse_args(["vault", "sync", "-c", "my.toml"])
    assert args_sync.command == "vault"
    assert args_sync.vault_command == "sync"
    assert args_sync.config == "my.toml"

    args_status = parser.parse_args(["vault", "status", "-c", "my.toml"])
    assert args_status.command == "vault"
    assert args_status.vault_command == "status"

    toml_path = tmp_path / "cfg.toml"
    db_dir = (tmp_path / "db").as_posix()
    src_dir = tmp_path / "docs"
    src_dir.mkdir()
    (src_dir / "a.pdf").write_bytes(b"abc")
    toml_path.write_text(
        f"""
[database]
target_db_base_path = "{db_dir}"

[documents]
enabled = true

[[documents.sources]]
id = "tax"
path = "{src_dir.as_posix()}"
category = "Income Tax"
type = "Form 16"
extensions = ["pdf"]
""",
        encoding="utf-8",
    )
    engine = ServiceContainer().create_engine()
    sync_res = engine.sync_vault(str(toml_path))
    assert sync_res.outcome == "SUCCESS"
    status = engine.get_vault_status(str(toml_path))
    assert status.enabled is True
    assert status.total_documents == 1
    assert status.last_outcome == "SUCCESS"

