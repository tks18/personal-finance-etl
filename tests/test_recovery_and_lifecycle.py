# pyright: reportPrivateUsage=false
"""Regression tests for writer lifecycle, split-commit recovery, and atomic snapshots.

Covers
------
- Fixture path portability and launching from directories containing spaces.
- Settings-anchored relative path resolution, ambiguous warehouse conflict detection,
  lock-before-open lifecycle ordering, and cross-process OS lock probing.
- Cross-store split-commit reconciliation across interrupted run states, repeated-startup
  idempotency, and verified recovery convergence guards.
- Staged snapshot archive validation (rejecting zero-byte, unrelated, mixed-run, and
  unresolved recovery pairs before modifying live files).
- Crash-safe database swaps with durable restore journals, caller-owned move tracking,
  rollback verification, and unresolved journal blocking.
- Statement hash policy defaults and explicit overrides, and strict ledger date parsing.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch

import duckdb
import polars as pl
import pytest

from personal_finance_etl.application.pipeline.lifecycle import RunLifecycleCoordinator
from personal_finance_etl.config.settings import HashPolicy, Settings, SourceHashPolicy
from personal_finance_etl.contracts.event_transport import NullEventQueue
from personal_finance_etl.contracts.lifecycle import CommitState
from personal_finance_etl.contracts.recovery import ActiveDatabaseState, RestoreOutcome
from personal_finance_etl.domain.tax.events.builder import BaseEventsBuilder
from personal_finance_etl.infrastructure.control_plane.connection import SQLiteManager
from personal_finance_etl.infrastructure.control_plane.facade import ControlPlane
from personal_finance_etl.infrastructure.operator.inspector import (
    LocalOperatorInspector,
    probe_pipeline_lock,
)
from personal_finance_etl.infrastructure.recovery.backup import SystemBackupManager
from personal_finance_etl.infrastructure.recovery.restore import SnapshotRestorer
from personal_finance_etl.infrastructure.warehouse.connection import DuckDBManager


def _create_valid_pair(
    base_dir: Path,
    run_id: str = "run-valid-001",
    *,
    sqlite_name: str = "Raw_Documents.sqlite",
    duckdb_name: str = "Personal_Finance_DB.duckdb",
    include_publication_marker: bool = True,
    recovery_required: bool = False,
) -> tuple[Path, Path]:
    """Create a coherent PFETL SQLite + DuckDB database pair."""
    base_dir.mkdir(parents=True, exist_ok=True)
    sqlite_path = base_dir / sqlite_name
    duckdb_path = base_dir / duckdb_name

    sqlite_mgr = SQLiteManager(str(base_dir), sqlite_name)
    sqlite_mgr.open()
    try:
        sqlite_mgr.ensure_schema()
        status = "RECOVERY_REQUIRED" if recovery_required else "SUCCESS"
        commit_state = "RECOVERY_REQUIRED" if recovery_required else "FULLY_COMMITTED"
        sqlite_mgr.conn.execute(
            "INSERT INTO cp_runs (run_id, started_at, finished_at, status, commit_state) "
            "VALUES (?, '2026-12-21T00:00:00', '2026-12-21T00:01:00', ?, ?)",
            (run_id, status, commit_state),
        )
    finally:
        sqlite_mgr.close()

    duck_mgr = DuckDBManager(str(base_dir), duckdb_name)
    duck_mgr.open()
    try:
        duck_mgr.ensure_schemas()
        if include_publication_marker:
            duck_mgr.conn.execute(
                "INSERT INTO meta.m_Publication_State (run_id, published_at, schema_version, status) "
                "VALUES (?, CURRENT_TIMESTAMP, 'v3', 'COMMITTED')",
                [run_id],
            )
    finally:
        duck_mgr.close()

    return sqlite_path, duckdb_path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _zip_pair(zip_path: Path, sqlite_path: Path, duckdb_path: Path) -> Path:
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(sqlite_path, sqlite_path.name)
        zf.write(duckdb_path, duckdb_path.name)
    return zip_path


# ---------------------------------------------------------------------------
# Path resolution, writer locking, and lifecycle ordering
# ---------------------------------------------------------------------------


def test_relative_base_path_anchored_to_toml_parent_and_preserves_toml_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Relative target_db_base_path resolves against TOML parent regardless of CWD."""
    profile_dir = tmp_path / "profile with spaces"
    profile_dir.mkdir()
    cwd_a = tmp_path / "cwd alpha"
    cwd_b = tmp_path / "cwd beta"
    cwd_a.mkdir()
    cwd_b.mkdir()

    cfg_path = profile_dir / "config.toml"
    cfg_path.write_text('[database]\ntarget_db_base_path = "outputs"\n', encoding="utf-8")

    monkeypatch.chdir(cwd_a)
    cfg_a = Settings.from_toml(cfg_path)
    monkeypatch.chdir(cwd_b)
    cfg_b = Settings.from_toml(cfg_path)

    expected = (profile_dir / "outputs").resolve()
    assert Path(cfg_a.resolved_base_path) == expected
    assert Path(cfg_b.resolved_base_path) == expected
    # Original configured relative string must remain untouched.
    assert cfg_a.database.target_db_base_path == "outputs"
    assert cfg_b.database.target_db_base_path == "outputs"


def test_ambiguous_legacy_and_anchored_paths_fail_loudly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If both CWD-relative and TOML-parent-relative warehouses exist, fail with both paths."""
    profile_dir = tmp_path / "profile"
    cwd_dir = tmp_path / "legacy_cwd"
    anchored_out = profile_dir / "outputs"
    legacy_out = cwd_dir / "outputs"
    anchored_out.mkdir(parents=True)
    legacy_out.mkdir(parents=True)

    (anchored_out / "Personal_Finance_DB.duckdb").write_bytes(b"anchored")
    (legacy_out / "Personal_Finance_DB.duckdb").write_bytes(b"legacy")

    cfg_path = profile_dir / "config.toml"
    cfg_path.write_text('[database]\ntarget_db_base_path = "outputs"\n', encoding="utf-8")

    monkeypatch.chdir(cwd_dir)
    with pytest.raises(ValueError) as exc_info:
        Settings.from_toml(cfg_path)

    msg = str(exc_info.value)
    assert str(anchored_out.resolve()) in msg
    assert str(legacy_out.resolve()) in msg


def test_lock_probe_detects_live_cross_process_writer_and_ignores_stale_file(
    tmp_path: Path,
) -> None:
    """probe_pipeline_lock reports True while another process holds the OS lock, False on stale file."""
    base_dir = tmp_path / "db dir"
    base_dir.mkdir()
    lock_path = base_dir / "pipeline.lock"

    # Absent lock file is unlocked and must not be created.
    assert probe_pipeline_lock(str(lock_path)) is False
    assert not lock_path.exists()

    # Start a child process that holds pipeline.lock until signaled via stdin.
    script = (
        "import sys; "
        "from filelock import FileLock; "
        "lock = FileLock(sys.argv[1]); "
        "lock.acquire(timeout=0); "
        "print('LOCKED', flush=True); "
        "sys.stdin.readline(); "
        "lock.release(); "
        "print('RELEASED', flush=True)"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", script, str(lock_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        assert proc.stdout.readline().strip() == "LOCKED"

        inspector = LocalOperatorInspector()
        storage = inspector.inspect_storage(
            str(base_dir), "Personal_Finance_DB.duckdb", "Raw_Documents.sqlite"
        )
        assert storage.is_locked is True

        # Second writer must be blocked.
        competing_cp = ControlPlane(str(base_dir), "Raw_Documents.sqlite")
        with pytest.raises(RuntimeError, match="currently running"):
            competing_cp.open()

        assert proc.stdin is not None
        proc.stdin.write("go\n")
        proc.stdin.flush()
        assert proc.stdout.readline().strip() == "RELEASED"
        proc.wait(timeout=5)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)

    # Stale leftover file alone must NOT report locked, must NOT be deleted, and must NOT be truncated.
    sentinel = b"owner-metadata-keep-me"
    lock_path.write_bytes(sentinel)
    assert lock_path.exists()
    assert probe_pipeline_lock(str(lock_path)) is False
    assert lock_path.exists()
    assert lock_path.read_bytes() == sentinel


def test_lifecycle_initialize_acquires_lock_before_opening_duckdb(tmp_path: Path) -> None:
    """RunLifecycleCoordinator.initialize acquires pipeline.lock before touching DuckDB."""
    base_dir = tmp_path / "outputs"
    base_dir.mkdir()

    cfg = Settings()
    cfg.database.target_db_base_path = str(base_dir)
    duck_mgr = DuckDBManager(str(base_dir), cfg.database.target_db_name)

    events: list[str] = []
    orig_cp_open = ControlPlane.open
    orig_duck_open = DuckDBManager.open

    def tracked_cp_open(self: ControlPlane) -> None:
        events.append("cp.open")
        orig_cp_open(self)

    def tracked_duck_open(self: DuckDBManager) -> object:
        events.append("duck.open")
        return orig_duck_open(self)

    lifecycle = RunLifecycleCoordinator(cfg, NullEventQueue(), duck_mgr)
    with (
        patch.object(ControlPlane, "open", tracked_cp_open),
        patch.object(DuckDBManager, "open", tracked_duck_open),
    ):
        lifecycle.initialize()
        lifecycle.teardown()

    assert events[:2] == ["cp.open", "duck.open"]


# ---------------------------------------------------------------------------
# Split-commit reconciliation and recovery convergence
# ---------------------------------------------------------------------------


def test_split_commit_reconciliation_cases_and_idempotency(tmp_path: Path) -> None:
    """Verify all five split-commit recovery outcomes and repeated-startup idempotency."""
    base_dir = tmp_path / "split_commit"
    sqlite_mgr = SQLiteManager(str(base_dir), "Raw_Documents.sqlite")
    sqlite_mgr.open()
    sqlite_mgr.ensure_schema()
    cp = ControlPlane(str(base_dir), "Raw_Documents.sqlite")
    cp.db = sqlite_mgr
    from personal_finance_etl.infrastructure.control_plane.run_repository import RunRepository

    repo = RunRepository(sqlite_mgr)
    try:
        # 1. Before DuckDB commits (not in published_run_ids) -> FAILED / ROLLED_BACK
        r_before = repo.start_run()
        # 2. After DuckDB commits, before SQLite commits -> RECOVERY_REQUIRED (no false rollback!)
        r_split = repo.start_run()
        # 3. After SQLite commits FULLY_COMMITTED, before finish_run -> SUCCESS / FULLY_COMMITTED
        r_post_commit = repo.start_run()
        repo.update_commit_state(r_post_commit, CommitState.FULLY_COMMITTED)

        published = {r_split, r_post_commit}

        # Run reconciliation twice to verify idempotency.
        needed_first = repo.reconcile_stale_runs(published_run_ids=published)
        needed_second = repo.reconcile_stale_runs(published_run_ids=published)

        assert needed_first == [r_split]
        assert needed_second == []

        st_before = repo.get_run_status(r_before)
        st_split = repo.get_run_status(r_split)
        st_post = repo.get_run_status(r_post_commit)
        assert st_before is not None and st_before["status"] == "FAILED"
        assert st_before["commit_state"] == CommitState.ROLLED_BACK.value
        assert st_split is not None and st_split["status"] == "RECOVERY_REQUIRED"
        assert st_split["commit_state"] == CommitState.RECOVERY_REQUIRED.value
        assert st_post is not None and st_post["status"] == "SUCCESS"
        assert st_post["commit_state"] == CommitState.FULLY_COMMITTED.value

        # 4. Evidence missing/unavailable (published_run_ids=None) -> RECOVERY_REQUIRED
        r_unknown = repo.start_run()
        assert repo.reconcile_stale_runs(published_run_ids=None) == [r_unknown]
        st_unknown = repo.get_run_status(r_unknown)
        assert st_unknown is not None and st_unknown["status"] == "RECOVERY_REQUIRED"

        # 5. mark_recovery_converged refuses unfinalized reconciling run
        r_bad_reconcile = repo.start_run()
        with pytest.raises(ValueError, match="not finalized"):
            repo.mark_recovery_converged(r_split, r_bad_reconcile)

        # Finalize a valid replacement run and verify convergence clears state once.
        repo.finish_run(r_bad_reconcile, "SUCCESS", commit_state=CommitState.FULLY_COMMITTED)
        repo.mark_recovery_converged(r_split, r_bad_reconcile)
        st_conv = repo.get_run_status(r_split)
        assert st_conv is not None and st_conv["status"] == "CONVERGED"
        assert r_split not in repo.get_recovery_required_runs()
    finally:
        sqlite_mgr.close()


# ---------------------------------------------------------------------------
# Pre-swap snapshot candidate validation
# ---------------------------------------------------------------------------


def test_restore_rejects_zero_byte_unrelated_and_mixed_run_candidates(tmp_path: Path) -> None:
    """Every invalid candidate leaves the active database pair byte-for-byte intact."""
    live_dir = tmp_path / "live"
    live_sqlite, live_duckdb = _create_valid_pair(live_dir, run_id="run-live-001")
    before_sqlite_hash = _sha256(live_sqlite)
    before_duckdb_hash = _sha256(live_duckdb)

    restorer = SnapshotRestorer(str(live_dir), str(live_sqlite), str(live_duckdb))

    # Case A: Zero-byte SQLite + valid empty DuckDB
    bad_a_dir = tmp_path / "bad_a"
    bad_a_dir.mkdir()
    zero_sqlite = bad_a_dir / live_sqlite.name
    zero_sqlite.write_bytes(b"")
    valid_empty_duck = bad_a_dir / live_duckdb.name
    duckdb.connect(str(valid_empty_duck)).close()
    zip_a = _zip_pair(tmp_path / "zero_sqlite.zip", zero_sqlite, valid_empty_duck)

    res_a = restorer.restore_snapshot(str(zip_a))
    assert res_a.outcome == RestoreOutcome.RESTORE_VALIDATION_FAILED
    assert res_a.active_database_state == ActiveDatabaseState.PREVIOUS_PAIR_INTACT
    assert _sha256(live_sqlite) == before_sqlite_hash
    assert _sha256(live_duckdb) == before_duckdb_hash

    # Case B: Unrelated SQLite/DuckDB schemas
    bad_b_dir = tmp_path / "bad_b"
    bad_b_dir.mkdir()
    rel_sqlite = bad_b_dir / live_sqlite.name
    with sqlite3.connect(str(rel_sqlite)) as conn:
        conn.execute("CREATE TABLE unrelated (id INT)")
    rel_duck = bad_b_dir / live_duckdb.name
    with duckdb.connect(str(rel_duck)) as dconn:
        dconn.execute("CREATE TABLE unrelated (id INT)")
    zip_b = _zip_pair(tmp_path / "unrelated.zip", rel_sqlite, rel_duck)

    res_b = restorer.restore_snapshot(str(zip_b))
    assert res_b.outcome == RestoreOutcome.RESTORE_VALIDATION_FAILED
    assert res_b.active_database_state == ActiveDatabaseState.PREVIOUS_PAIR_INTACT
    assert _sha256(live_sqlite) == before_sqlite_hash
    assert _sha256(live_duckdb) == before_duckdb_hash

    # Case C: Mixed-run pair (DuckDB run_id absent from SQLite cp_runs)
    bad_c_dir = tmp_path / "bad_c"
    bad_c_sqlite, _ = _create_valid_pair(bad_c_dir / "s", run_id="run-alpha")
    _, bad_c_duckdb = _create_valid_pair(bad_c_dir / "d", run_id="run-beta")
    zip_c = _zip_pair(tmp_path / "mixed_run.zip", bad_c_sqlite, bad_c_duckdb)

    res_c = restorer.restore_snapshot(str(zip_c))
    assert res_c.outcome == RestoreOutcome.RESTORE_VALIDATION_FAILED
    assert res_c.active_database_state == ActiveDatabaseState.PREVIOUS_PAIR_INTACT
    assert _sha256(live_sqlite) == before_sqlite_hash
    assert _sha256(live_duckdb) == before_duckdb_hash


def test_backup_refuses_recovery_required_pair(tmp_path: Path) -> None:
    """SystemBackupManager refuses to advertise an unresolved RECOVERY_REQUIRED pair as healthy."""
    live_dir = tmp_path / "live_rec"
    _create_valid_pair(live_dir, run_id="run-div-001", recovery_required=True)
    mgr = SystemBackupManager(str(live_dir))
    res = mgr.create_snapshot()
    assert res.is_success is False
    assert res.error_message is not None
    assert "RECOVERY_REQUIRED" in res.error_message


# ---------------------------------------------------------------------------
# Crash-safe database swaps and durable restore journal
# ---------------------------------------------------------------------------


def test_partial_backup_rename_failure_rolls_back_all_prior_moves(tmp_path: Path) -> None:
    """When DuckDB's backup rename fails after SQLite moved, SQLite is restored intact."""
    live_dir = tmp_path / "live_swap"
    live_sqlite, live_duckdb = _create_valid_pair(live_dir, run_id="run-orig")
    before_sqlite_hash = _sha256(live_sqlite)
    before_duckdb_hash = _sha256(live_duckdb)

    cand_dir = tmp_path / "cand_swap"
    cand_sqlite, cand_duckdb = _create_valid_pair(cand_dir, run_id="run-new")
    valid_zip = _zip_pair(tmp_path / "valid_swap.zip", cand_sqlite, cand_duckdb)

    real_replace = os.replace
    call_count = {"duck_bak": 0}

    def fail_on_duckdb_backup(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        src_s = os.fspath(src)
        dst_s = os.fspath(dst)
        if src_s.endswith("Personal_Finance_DB.duckdb") and ".restore_bak." in dst_s:
            call_count["duck_bak"] += 1
            if call_count["duck_bak"] == 1:
                raise OSError("Simulated DuckDB rename failure")
        real_replace(src, dst)

    restorer = SnapshotRestorer(str(live_dir), str(live_sqlite), str(live_duckdb))
    with patch("os.replace", side_effect=fail_on_duckdb_backup):
        res = restorer.restore_snapshot(str(valid_zip))

    assert res.outcome == RestoreOutcome.RESTORE_INSTALL_FAILED_ROLLED_BACK
    assert res.active_database_state == ActiveDatabaseState.PREVIOUS_PAIR_INTACT
    assert live_sqlite.exists()
    assert live_duckdb.exists()
    assert _sha256(live_sqlite) == before_sqlite_hash
    assert _sha256(live_duckdb) == before_duckdb_hash


def test_unresolved_journal_blocks_subsequent_restore(tmp_path: Path) -> None:
    """An unresolved prior restore journal stops new restores with INSPECTION_REQUIRED."""
    live_dir = tmp_path / "live_journal"
    live_sqlite, live_duckdb = _create_valid_pair(live_dir, run_id="run-orig")
    cand_dir = tmp_path / "cand_journal"
    cand_sqlite, cand_duckdb = _create_valid_pair(cand_dir, run_id="run-new")
    valid_zip = _zip_pair(tmp_path / "valid_journal.zip", cand_sqlite, cand_duckdb)

    journal = live_dir / ".pfetl_restore_journal.deadbeef.json"
    journal.write_text('{"status": "INSPECTION_REQUIRED"}', encoding="utf-8")

    restorer = SnapshotRestorer(str(live_dir), str(live_sqlite), str(live_duckdb))
    res = restorer.restore_snapshot(str(valid_zip))
    assert res.outcome == RestoreOutcome.RESTORE_STATE_UNCERTAIN
    assert res.active_database_state == ActiveDatabaseState.INSPECTION_REQUIRED
    assert journal.exists()


# ---------------------------------------------------------------------------
# Statement hash policy and ledger date parsing
# ---------------------------------------------------------------------------


def test_statements_hash_policy_defaults_to_content_and_preserves_explicit_none() -> None:
    """Default statements policy is CONTENT, while explicit NONE is preserved."""
    default_policy = SourceHashPolicy()
    assert default_policy.statements == HashPolicy.CONTENT
    assert default_policy.should_check_hash("stock_orders") is True

    explicit_none = SourceHashPolicy(statements=HashPolicy.NONE)
    assert explicit_none.statements == HashPolicy.NONE
    assert explicit_none.should_check_hash("stock_orders") is False


def test_polars_ledger_date_parsing_valid_and_malformed() -> None:
    """_validate_ledger_date parses valid ISO strings cleanly and rejects malformed dates."""
    valid_df = pl.DataFrame({"Source_ID": ["T1", "T2"], "DATE": ["2026-04-01", " 2026-04-02 "]})
    parsed = BaseEventsBuilder._validate_ledger_date(valid_df, "income")
    assert parsed["Event_Date"].dtype == pl.Date
    assert parsed["Event_Date"].to_list()[0].isoformat() == "2026-04-01"

    bad_df = pl.DataFrame({"Source_ID": ["T_BAD"], "DATE": ["not-a-date"]})
    with pytest.raises(ValueError, match="is invalid"):
        BaseEventsBuilder._validate_ledger_date(bad_df, "income")


def test_legacy_cwd_only_relative_warehouse_fails_loudly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Existing DB files exclusively at legacy CWD-relative path must not be silently bypassed."""
    profile_dir = tmp_path / "profile"
    profile_dir.mkdir()
    cwd_dir = tmp_path / "legacy_cwd"
    legacy_out = cwd_dir / "outputs"
    legacy_out.mkdir(parents=True)
    (legacy_out / "Personal_Finance_DB.duckdb").write_bytes(b"legacy")

    cfg_path = profile_dir / "config.toml"
    cfg_path.write_text('[database]\ntarget_db_base_path = "outputs"\n', encoding="utf-8")

    monkeypatch.chdir(cwd_dir)
    with pytest.raises(ValueError) as exc_info:
        Settings.from_toml(cfg_path)

    msg = str(exc_info.value)
    assert str((profile_dir / "outputs").resolve()) in msg
    assert str(legacy_out.resolve()) in msg


def test_restore_rejects_stale_duckdb_publication_when_sqlite_is_newer(tmp_path: Path) -> None:
    """SQLite containing runs A and B while DuckDB only has publication A must be rejected."""
    live_dir = tmp_path / "live_stale_pub"
    live_sqlite, live_duckdb = _create_valid_pair(live_dir, run_id="run-live")
    before_sqlite_hash = _sha256(live_sqlite)
    before_duckdb_hash = _sha256(live_duckdb)

    cand_dir = tmp_path / "cand_stale_pub"
    cand_sqlite, cand_duckdb = _create_valid_pair(cand_dir, run_id="run-A")
    conn = sqlite3.connect(str(cand_sqlite))
    try:
        conn.execute(
            "INSERT INTO cp_runs (run_id, started_at, finished_at, status, commit_state) "
            "VALUES ('run-B', '2026-12-21T01:00:00', '2026-12-21T01:01:00', 'SUCCESS', 'FULLY_COMMITTED')"
        )
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    stale_zip = _zip_pair(tmp_path / "stale_duck.zip", cand_sqlite, cand_duckdb)

    restorer = SnapshotRestorer(str(live_dir), str(live_sqlite), str(live_duckdb))
    res = restorer.restore_snapshot(str(stale_zip))
    assert res.outcome == RestoreOutcome.RESTORE_VALIDATION_FAILED
    assert res.active_database_state == ActiveDatabaseState.PREVIOUS_PAIR_INTACT
    assert res.error_message is not None
    assert "run-A" in res.error_message and "run-B" in res.error_message
    assert _sha256(live_sqlite) == before_sqlite_hash
    assert _sha256(live_duckdb) == before_duckdb_hash


def test_restore_rejects_empty_publication_marker_and_asymmetric_pair(tmp_path: Path) -> None:
    """Empty publication marker alongside committed SQLite run (or vice versa) must be rejected."""
    live_dir = tmp_path / "live_asym"
    live_sqlite, live_duckdb = _create_valid_pair(live_dir, run_id="run-live")
    restorer = SnapshotRestorer(str(live_dir), str(live_sqlite), str(live_duckdb))

    # Case 1: SQLite has committed run-A, DuckDB m_Publication_State is empty
    c1_dir = tmp_path / "cand_empty_pub"
    c1_sqlite, c1_duckdb = _create_valid_pair(c1_dir, run_id="run-A")
    with duckdb.connect(str(c1_duckdb)) as dconn:
        dconn.execute("DELETE FROM meta.m_Publication_State")
    z1 = _zip_pair(tmp_path / "empty_pub.zip", c1_sqlite, c1_duckdb)
    r1 = restorer.restore_snapshot(str(z1))
    assert r1.outcome == RestoreOutcome.RESTORE_VALIDATION_FAILED
    assert r1.active_database_state == ActiveDatabaseState.PREVIOUS_PAIR_INTACT

    # Case 2: SQLite has no committed runs, DuckDB has publication run-A
    c2_dir = tmp_path / "cand_empty_cp"
    c2_sqlite, c2_duckdb = _create_valid_pair(c2_dir, run_id="run-A")
    conn = sqlite3.connect(str(c2_sqlite))
    try:
        conn.execute("DELETE FROM cp_runs")
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    z2 = _zip_pair(tmp_path / "empty_cp.zip", c2_sqlite, c2_duckdb)
    r2 = restorer.restore_snapshot(str(z2))
    assert r2.outcome == RestoreOutcome.RESTORE_VALIDATION_FAILED
    assert r2.active_database_state == ActiveDatabaseState.PREVIOUS_PAIR_INTACT


def test_restore_rejects_legacy_duckdb_without_publication_marker(tmp_path: Path) -> None:
    """DuckDB archives missing meta.m_Publication_State are blocked from automatic restore."""
    live_dir = tmp_path / "live_legacy"
    live_sqlite, live_duckdb = _create_valid_pair(live_dir, run_id="run-live")

    legacy_dir = tmp_path / "cand_legacy"
    legacy_sqlite, legacy_duckdb = _create_valid_pair(
        legacy_dir, run_id="run-legacy", include_publication_marker=False
    )
    with duckdb.connect(str(legacy_duckdb)) as dconn:
        dconn.execute("DROP TABLE meta.m_Publication_State")
    legacy_zip = _zip_pair(tmp_path / "legacy.zip", legacy_sqlite, legacy_duckdb)

    restorer = SnapshotRestorer(str(live_dir), str(live_sqlite), str(live_duckdb))
    res = restorer.restore_snapshot(str(legacy_zip))
    assert res.outcome == RestoreOutcome.RESTORE_VALIDATION_FAILED
    assert res.active_database_state == ActiveDatabaseState.PREVIOUS_PAIR_INTACT
    assert res.error_message is not None
    assert "m_Publication_State" in res.error_message


def test_interrupted_restore_journal_blocks_startup_control_plane_and_backup(
    tmp_path: Path,
) -> None:
    """Interrupted restore journal prevents creating a fresh SQLite DB on startup, open, or backup."""
    base_dir = tmp_path / "interrupted_restore"
    sqlite_path, duckdb_path = _create_valid_pair(base_dir, run_id="run-orig")
    duck_hash = _sha256(duckdb_path)

    # Simulate restore killed right after original SQLite was renamed to backup.
    bak_sqlite = base_dir / f"{sqlite_path.name}.restore_bak.abcd1234"
    os.replace(sqlite_path, bak_sqlite)
    journal = base_dir / ".pfetl_restore_journal.abcd1234.json"
    journal.write_text('{"status": "BACKING_UP"}', encoding="utf-8")

    # 1. Pipeline startup must fail closed without creating a fresh SQLite file.
    cfg = Settings()
    cfg.database.target_db_base_path = str(base_dir)
    duck_mgr = DuckDBManager(str(base_dir), cfg.database.target_db_name)
    lifecycle = RunLifecycleCoordinator(cfg, NullEventQueue(), duck_mgr)
    with pytest.raises(RuntimeError, match="unresolved interrupted restore"):
        lifecycle.initialize()
    assert not sqlite_path.exists()

    # 2. Direct ControlPlane.open must fail closed without creating a fresh SQLite file.
    cp = ControlPlane(str(base_dir), cfg.database.raw_document_store_name)
    with pytest.raises(RuntimeError, match="unresolved interrupted restore"):
        cp.open()
    assert not sqlite_path.exists()

    # 3. Backup must refuse to snapshot while restore artifacts are unresolved.
    mgr = SystemBackupManager(str(base_dir))
    snap_res = mgr.create_snapshot()
    assert snap_res.is_success is False
    assert snap_res.error_message is not None
    assert "unresolved interrupted restore" in snap_res.error_message

    # Evidence must stay completely intact.
    assert journal.exists()
    assert bak_sqlite.exists()
    assert _sha256(duckdb_path) == duck_hash
