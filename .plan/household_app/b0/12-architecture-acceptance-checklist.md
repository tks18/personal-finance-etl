# 12 - Architecture Acceptance Checklist

## Locked
- [x] Android is the sole authoritative writer.
- [x] Windows is read-only.
- [x] Android + Windows only.
- [x] Household persistence is separate from PFETL Core.
- [x] `household.db` owns financial/semantic state.
- [x] `household_evidence.db` owns retained evidence/provenance.
- [x] Evidence bytes are retained as SQLite BLOBs and hashed.
- [x] Both DBs form one coordinated recovery unit.
- [x] Google Drive receives verified snapshots, not a live SQLite database.
- [x] Daily automatic off-device publication is required.
- [x] No Household pipeline-style run model.
- [x] No Household DuckDB in B1.
- [x] Money Manager paired transfer mechanics are preserved for parity.
- [x] `DO_TYPE=7` migrates as opening balance and is excluded from income/expense/transfer analytics.
- [x] Useful Money Manager UX/analytics are parity scope.
- [x] Android is the full feature surface; Windows may have rich read-only analytics.
- [x] Recurrence/templates/tags may use cleaner internals while preserving useful behavior.
- [x] Legacy SMS macro tables are not physical parity requirements.
- [x] Production MMBAK archaeology is complete; no more personal backups are required.

## Must be closed by technology spike / final review
- [ ] exact SQLite library/migration stack;
- [ ] whether both databases require full at-rest encryption;
- [ ] encryption/key recovery design for Drive snapshots;
- [ ] exact snapshot container/atomic publication mechanism;
- [ ] exact Google Drive API/auth strategy;
- [ ] evidence BLOB streaming/performance limits;
- [ ] Windows snapshot staging/cache protection;
- [ ] exact Core first-party consumption contract;
- [ ] final automation scheduling/materialization rules;
- [ ] final Android navigation/design system and Windows adaptive layout.

## Implementation-plan gate
Generate implementation phases only when every unchecked item is either:
1. closed by an approved decision; or
2. deliberately scoped to a bounded implementation choice that cannot alter the financial/persistence architecture.

No phase file may contain "decide architecture" as implementation work.
