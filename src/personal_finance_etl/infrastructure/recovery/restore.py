"""Atomic restore and roll-back mechanics for coordinated database pairs.

Owns
----
- SnapshotRestorer: Atomically restores SQLite and DuckDB database pairs from a snapshot zip archive.
- Archive safety, member uniqueness, zero-length rejection, and path traversal validation.
- PFETL-specific schema anchor and publication-identity validation on staged copies.
- Durable swap journal, caller-owned move tracking, and rollback verification.

Does not own
-------------
- Snapshot archive creation (owned by infrastructure.recovery.backup).
- Shared database validation rules (owned by infrastructure.recovery.validation).
- Recovery workflow orchestration (owned by application.recovery).
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import tempfile
import uuid
import zipfile
from datetime import UTC, datetime

from filelock import FileLock, Timeout

from personal_finance_etl.contracts.recovery import (
    ActiveDatabaseState,
    RestoreOutcome,
    RestoreResult,
)
from personal_finance_etl.infrastructure.observability.diagnostics import (
    get_observability_diagnostics,
)
from personal_finance_etl.infrastructure.recovery.journal import (
    JOURNAL_PREFIX,
    JOURNAL_SUFFIX,
    find_stranded_restore_backups,
    find_unresolved_restore_journals,
)
from personal_finance_etl.infrastructure.recovery.validation import (
    validate_candidate_pair,
    validate_duckdb_candidate,
    validate_sqlite_candidate,
)

diagnostics = get_observability_diagnostics("personal_finance_etl.recovery.restore")

__all__ = ["SnapshotRestorer"]


class SnapshotRestorer:
    """Coordinates atomic extraction, validation, and rollback-safe installation of snapshot archives.

    Parameters
    ----------
    base_path : str
        Directory containing the production database files.
    sqlite_path : str
        Full filesystem path to the production SQLite database file.
    duckdb_path : str
        Full filesystem path to the production DuckDB database file.
    """

    def __init__(
        self,
        base_path: str,
        sqlite_path: str,
        duckdb_path: str,
    ) -> None:
        self.base_path = base_path
        self.sqlite_path = sqlite_path
        self.duckdb_path = duckdb_path

    @staticmethod
    def _validate_sqlite(db_path: str) -> None:
        """Verify structural integrity and PFETL schema anchors of a staged SQLite copy."""
        validate_sqlite_candidate(db_path)

    @staticmethod
    def _validate_duckdb(db_path: str) -> None:
        """Verify PFETL schemas and checkpoint an extracted DuckDB copy before swap."""
        validate_duckdb_candidate(db_path, checkpoint=True)

    @staticmethod
    def _validate_archive_members(
        members: list[zipfile.ZipInfo],
        required_names: set[str],
        allowed_names: set[str],
    ) -> None:
        """Validate safety, uniqueness, non-zero size, and completeness of zip archive members."""
        names = [item.filename.replace("\\", "/") for item in members]
        member_names = set(names)

        if len(names) != len(member_names):
            raise ValueError("Invalid coordinated snapshot: duplicate archive members.")

        invalid_paths = {
            name
            for name in names
            if name.startswith("/") or "/" in name or "\\" in name or name in {"", ".", ".."}
        }
        if invalid_paths:
            raise ValueError(
                f"Invalid coordinated snapshot path(s): {', '.join(sorted(invalid_paths))}"
            )

        symlinks = [item.filename for item in members if stat.S_ISLNK(item.external_attr >> 16)]
        if symlinks:
            raise ValueError("Invalid coordinated snapshot: symbolic links are not allowed.")

        zero_length = [
            item.filename
            for item in members
            if item.filename in required_names and item.file_size == 0
        ]
        if zero_length:
            raise ValueError(
                f"Invalid coordinated snapshot: zero-length required member(s): "
                f"{', '.join(sorted(zero_length))}"
            )

        missing = required_names - member_names
        if missing:
            raise ValueError(
                f"Invalid coordinated snapshot. Missing required database(s): {', '.join(sorted(missing))}"
            )

        unexpected = member_names - allowed_names
        if unexpected:
            raise ValueError(
                f"Invalid coordinated snapshot. Unexpected file(s): {', '.join(sorted(unexpected))}"
            )

    def _find_unresolved_journals(self) -> list[str]:
        """Return any unresolved restore journal files present in base_path."""
        return [str(p) for p in find_unresolved_restore_journals(self.base_path)]

    @staticmethod
    def _write_journal(journal_path: str, payload: dict[str, object]) -> None:
        """Persist restore journal state atomically."""
        tmp_path = f"{journal_path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, journal_path)

    def _validate_and_extract_archive(
        self,
        zip_path: str,
        temp_extract_dir: str,
    ) -> None:
        """Validate archive structure, member security, pair coherence, and extract to temp directory."""
        required_names = {os.path.basename(self.sqlite_path), os.path.basename(self.duckdb_path)}
        duckdb_wal_name = os.path.basename(self.duckdb_path) + ".wal"
        allowed_names = required_names | {duckdb_wal_name}

        with zipfile.ZipFile(zip_path, "r") as archive:
            members = [item for item in archive.infolist() if not item.is_dir()]
            self._validate_archive_members(members, required_names, allowed_names)

            bad_member = archive.testzip()
            if bad_member is not None:
                raise ValueError(f"Snapshot archive is corrupt: {bad_member}")

            archive.extractall(temp_extract_dir)

        extracted_sqlite = os.path.join(temp_extract_dir, os.path.basename(self.sqlite_path))
        extracted_duckdb = os.path.join(temp_extract_dir, os.path.basename(self.duckdb_path))

        validate_candidate_pair(
            extracted_sqlite,
            extracted_duckdb,
            checkpoint=True,
            reject_recovery_required=True,
            allow_legacy=False,
        )

    @staticmethod
    def _backup_active_files(
        active_paths: list[str],
        op_id: str,
        backed_up_files: list[tuple[str, str]],
        journal_path: str | None = None,
        journal_state: dict[str, object] | None = None,
    ) -> list[tuple[str, str]]:
        """Rename active files to unique operation-specific backup copies, recording moves in-place."""
        for original_path in active_paths:
            if not os.path.exists(original_path):
                continue
            backup_path = f"{original_path}.restore_bak.{op_id}"
            if os.path.exists(backup_path):
                raise FileExistsError(
                    f"Refusing to overwrite existing restore backup file: {backup_path}"
                )
            os.replace(original_path, backup_path)
            backed_up_files.append((original_path, backup_path))
            if journal_path is not None and journal_state is not None:
                journal_state["backed_up_files"] = [
                    {"original": orig, "backup": bak} for orig, bak in backed_up_files
                ]
                SnapshotRestorer._write_journal(journal_path, journal_state)
        return backed_up_files

    @staticmethod
    def _verify_original_state(
        active_paths: list[str],
        originally_existing: set[str],
        backed_up_files: list[tuple[str, str]],
    ) -> bool:
        """Verify that every originally existing active file is restored and no backup remains stranded."""
        for path in originally_existing:
            if not os.path.exists(path):
                diagnostics.critical("Rollback verification failed: missing original file %s", path)
                return False
        for path in active_paths:
            if path not in originally_existing and os.path.exists(path):
                diagnostics.critical(
                    "Rollback verification failed: unexpected newly created file %s remains", path
                )
                return False
        for _, backup_path in backed_up_files:
            if os.path.exists(backup_path):
                diagnostics.critical(
                    "Rollback verification failed: backup file %s still exists", backup_path
                )
                return False
        return True

    @staticmethod
    def _rollback_active_files(
        backed_up_files: list[tuple[str, str]],
        installed_paths: list[str],
        active_paths: list[str] | None = None,
        originally_existing: set[str] | None = None,
    ) -> bool:
        """Roll back partially installed files and verify original state."""
        try:
            for installed_path in reversed(installed_paths):
                if os.path.exists(installed_path):
                    os.remove(installed_path)

            for original_path, backup_path in reversed(backed_up_files):
                if os.path.exists(backup_path):
                    if os.path.exists(original_path):
                        os.remove(original_path)
                    os.replace(backup_path, original_path)

            if active_paths is not None and originally_existing is not None:
                return SnapshotRestorer._verify_original_state(
                    active_paths, originally_existing, backed_up_files
                )
            return True
        except Exception as rb_err:
            diagnostics.critical("RESTORE CRITICAL ERROR: Rollback failed: %s", rb_err)
            return False

    @staticmethod
    def _cleanup_restore_backups(backed_up_files: list[tuple[str, str]]) -> None:
        """Remove operation-specific temporary recovery copies after verified install."""
        for _, backup_path in backed_up_files:
            try:
                if os.path.exists(backup_path):
                    os.remove(backup_path)
            except OSError as cleanup_error:
                diagnostics.warning(
                    "Restored successfully but could not remove recovery file %s: %s",
                    backup_path,
                    cleanup_error,
                )

    def _install_restored_databases(
        self,
        temp_extract_dir: str,
        op_id: str | None = None,
        journal_path: str | None = None,
    ) -> tuple[bool, str | None, bool]:
        """Atomically swap current databases with staged copies, keeping durable move records."""
        active_op_id = op_id or uuid.uuid4().hex
        active_journal_path = journal_path or os.path.join(
            self.base_path, f"{JOURNAL_PREFIX}{active_op_id}{JOURNAL_SUFFIX}"
        )

        duckdb_wal_name = os.path.basename(self.duckdb_path) + ".wal"
        restore_names = [os.path.basename(self.sqlite_path), os.path.basename(self.duckdb_path)]
        if os.path.isfile(os.path.join(temp_extract_dir, duckdb_wal_name)):
            restore_names.append(duckdb_wal_name)

        active_paths = [
            self.sqlite_path,
            self.sqlite_path + "-wal",
            self.sqlite_path + "-shm",
            self.duckdb_path,
            self.duckdb_path + ".wal",
        ]
        originally_existing = {p for p in active_paths if os.path.exists(p)}
        backed_up_files: list[tuple[str, str]] = []
        installed_paths: list[str] = []

        journal_state: dict[str, object] = {
            "op_id": active_op_id,
            "created_at": datetime.now(UTC).isoformat(),
            "status": "PLANNED",
            "planned_moves": [
                {
                    "original": os.path.join(self.base_path, name),
                    "staged": os.path.join(temp_extract_dir, name),
                    "backup": f"{os.path.join(self.base_path, name)}.restore_bak.{active_op_id}",
                }
                for name in restore_names
            ],
            "originally_existing": sorted(originally_existing),
            "backed_up_files": [],
            "installed_paths": [],
        }

        try:
            self._write_journal(active_journal_path, journal_state)
            journal_state["status"] = "BACKING_UP"
            self._write_journal(active_journal_path, journal_state)

            self._backup_active_files(
                active_paths,
                active_op_id,
                backed_up_files,
                journal_path=active_journal_path,
                journal_state=journal_state,
            )

            journal_state["status"] = "INSTALLING"
            self._write_journal(active_journal_path, journal_state)

            for name in restore_names:
                src = os.path.join(temp_extract_dir, name)
                dst = os.path.join(self.base_path, name)
                os.replace(src, dst)
                installed_paths.append(dst)
                journal_state["installed_paths"] = list(installed_paths)
                self._write_journal(active_journal_path, journal_state)

            journal_state["status"] = "VALIDATING"
            self._write_journal(active_journal_path, journal_state)

            validate_candidate_pair(
                self.sqlite_path,
                self.duckdb_path,
                checkpoint=False,
                reject_recovery_required=True,
                allow_legacy=False,
            )
        except Exception as install_err:
            rollback_ok = self._rollback_active_files(
                backed_up_files,
                installed_paths,
                active_paths=active_paths,
                originally_existing=originally_existing,
            )
            journal_state["status"] = "ROLLED_BACK" if rollback_ok else "INSPECTION_REQUIRED"
            journal_state["error_message"] = str(install_err)
            try:
                self._write_journal(active_journal_path, journal_state)
                if rollback_ok:
                    os.remove(active_journal_path)
            except OSError as journal_err:
                diagnostics.warning(
                    "Could not finalize restore journal %s: %s", active_journal_path, journal_err
                )
            return False, str(install_err), rollback_ok

        self._cleanup_restore_backups(backed_up_files)
        try:
            if os.path.exists(active_journal_path):
                os.remove(active_journal_path)
        except OSError as cleanup_err:
            diagnostics.warning(
                "Restored successfully but could not remove restore journal %s: %s",
                active_journal_path,
                cleanup_err,
            )
        return True, None, True

    def _execute_restore_under_lock(self, zip_path: str, temp_extract_dir: str) -> RestoreResult:
        """Perform validation and swap under active pipeline lock."""
        unresolved_journals = self._find_unresolved_journals()
        stranded_backups = [str(p) for p in find_stranded_restore_backups(self.base_path)]
        if unresolved_journals or stranded_backups:
            details: list[str] = []
            if unresolved_journals:
                details.append(
                    "journal(s): " + ", ".join(os.path.basename(p) for p in unresolved_journals)
                )
            if stranded_backups:
                details.append(
                    "stranded backup file(s): "
                    + ", ".join(os.path.basename(p) for p in stranded_backups)
                )
            msg = (
                "Cannot restore snapshot: unresolved prior restore state found "
                f"({'; '.join(details)}). Operator inspection is required before attempting another restore."
            )
            diagnostics.error(msg)
            return RestoreResult(
                outcome=RestoreOutcome.RESTORE_STATE_UNCERTAIN,
                active_database_state=ActiveDatabaseState.INSPECTION_REQUIRED,
                error_message=msg,
            )

        try:
            self._validate_and_extract_archive(zip_path, temp_extract_dir)
        except Exception as val_err:
            msg = f"Snapshot validation failed: {val_err}"
            diagnostics.error(msg)
            return RestoreResult(
                outcome=RestoreOutcome.RESTORE_VALIDATION_FAILED,
                active_database_state=ActiveDatabaseState.PREVIOUS_PAIR_INTACT,
                error_message=msg,
            )

        op_id = uuid.uuid4().hex
        journal_path = os.path.join(self.base_path, f"{JOURNAL_PREFIX}{op_id}{JOURNAL_SUFFIX}")
        success, err_msg, rollback_success = self._install_restored_databases(
            temp_extract_dir, op_id=op_id, journal_path=journal_path
        )
        if not success:
            if rollback_success:
                diagnostics.warning(
                    "Restore installation failed; successfully rolled back to intact previous database pair: %s",
                    err_msg,
                )
                return RestoreResult(
                    outcome=RestoreOutcome.RESTORE_INSTALL_FAILED_ROLLED_BACK,
                    active_database_state=ActiveDatabaseState.PREVIOUS_PAIR_INTACT,
                    error_message=err_msg,
                )
            diagnostics.error(
                "Restore installation failed and rollback could not be guaranteed; operator inspection required."
            )
            return RestoreResult(
                outcome=RestoreOutcome.RESTORE_STATE_UNCERTAIN,
                active_database_state=ActiveDatabaseState.INSPECTION_REQUIRED,
                error_message=f"Installation failed ({err_msg}); rollback failed. Inspection required.",
            )

        diagnostics.info("Coordinated snapshot restored from %s to %s", zip_path, self.base_path)
        return RestoreResult(
            outcome=RestoreOutcome.RESTORE_SUCCEEDED,
            active_database_state=ActiveDatabaseState.NEW_PAIR_INSTALLED,
        )

    def restore_snapshot(self, zip_path: str) -> RestoreResult:
        """Restore the database pair atomically, reporting outcome and active database state."""
        if not os.path.isfile(zip_path):
            msg = f"Backup file not found: {zip_path}"
            diagnostics.error(msg)
            return RestoreResult(
                outcome=RestoreOutcome.RESTORE_VALIDATION_FAILED,
                active_database_state=ActiveDatabaseState.PREVIOUS_PAIR_INTACT,
                error_message=msg,
            )

        os.makedirs(self.base_path or ".", exist_ok=True)
        lock_path = os.path.join(self.base_path, "pipeline.lock")
        # Stage beside destination so os.replace stays on the same filesystem.
        temp_extract_dir = tempfile.mkdtemp(prefix=".snapshot_stage_", dir=self.base_path)

        try:
            with FileLock(lock_path, timeout=0):
                return self._execute_restore_under_lock(zip_path, temp_extract_dir)
        except Timeout:
            msg = "Cannot restore snapshot: Pipeline is currently running."
            diagnostics.error(msg)
            return RestoreResult(
                outcome=RestoreOutcome.RESTORE_VALIDATION_FAILED,
                active_database_state=ActiveDatabaseState.PREVIOUS_PAIR_INTACT,
                error_message=msg,
            )
        except PermissionError as pe:
            msg = (
                "Cannot restore snapshot: A database or backup file is currently in use. "
                "Close active dashboards or database tools and try again."
            )
            diagnostics.error("%s (%s)", msg, pe)
            return RestoreResult(
                outcome=RestoreOutcome.RESTORE_VALIDATION_FAILED,
                active_database_state=ActiveDatabaseState.PREVIOUS_PAIR_INTACT,
                error_message=msg,
            )
        finally:
            if os.path.exists(temp_extract_dir):
                shutil.rmtree(temp_extract_dir, ignore_errors=True)
