# PFETL Household — Canonical B0 Product & Architecture Specification

## Status
Canonical product/architecture authority for PFETL Household B1. This pack consolidates the accepted Money Manager archaeology, product requirements, architecture freeze, UX/analytics requirements, security/recovery decisions and technology-validation conclusions.

Implementation agents must use this B0 pack as the **WHY / WHAT authority** and the sibling `../implementation/` pack as the **HOW / WHEN authority**. If an implementation phase conflicts with B0, **STOP** and resolve the conflict; do not silently choose one.

## Product definition
PFETL Household is an **Android-first, single-writer household finance application** replacing Money Manager for Shan's transactional workflow. Android is the complete authoritative application. Windows is a **read-only companion** for browsing the published Household state, evidence, and analytics.

The first delivery objective is **Money Manager parity for the financial mechanics and user experience Shan relies on**. PFETL-native improvements are layered around that parity model without silently redesigning confirmed Money Manager mechanics.

## Locked topology
```text
                         ANDROID
                   authoritative writer
                           |
              +------------+------------+
              |                         |
              v                         v
       household.db             household_evidence.db
       financial/semantic       evidence/provenance
       transactional truth      retained raw bytes
              |                         |
              +------------+------------+
                           |
                    coordinated snapshot
                           |
                           v
                      GOOGLE DRIVE
                  automatic daily publish
                           |
                           v
                        WINDOWS
                    read-only companion
```

Both SQLite databases are owned by Household and are completely independent of PFETL Core's Control Plane SQLite and DuckDB warehouse.

## Superseded B0 assumptions
The following earlier ideas are rejected:
- multi-writer Android/Windows synchronization;
- Windows transaction editing;
- operation/change-journal sync between Android and Windows;
- Household pipeline-style `runs` merely because Core has runs;
- direct reuse of Core's Control Plane database;
- DuckDB inside Household without a demonstrated workload;
- filesystem-only evidence as canonical truth;
- redesigning Money Manager paired transfers into a single transfer row before parity;
- iOS/macOS/Linux/Web scope.

## Architecture principles
1. **Parity before redesign.** Confirmed Money Manager financial representation remains compatible during B1.
2. **Better engineering may surround parity.** Strong typing, constraints, tests, evidence retention, security and recovery may improve without changing financial behavior.
3. **Android owns mutation.** Financial records, automation, evidence ingestion, migration, settings and snapshot publication happen on Android.
4. **Windows is structurally read-only.** It may provide rich analytics and evidence reproduction but no financial mutations.
5. **Two SQLite databases form one recovery unit.** `household.db` and `household_evidence.db` are snapshotted/restored together.
6. **Evidence is self-contained.** Original attached bytes are retained as SQLite BLOBs and can be reproduced after the original file disappears.
7. **Google Drive distributes snapshots; it does not host a live SQLite database.**
8. **Household analytics are operational.** PFETL Core/Studio remain responsible for deeper cross-domain analytics.
9. **No generic infrastructure without recurring value.**

## Money Manager parity classes
- **Exact parity:** mechanics used by Shan and observed/documented, including paired transfers and opening balances.
- **Equivalent-or-better:** useful behavior such as recurring transactions, templates/bookmarks and tags where internal Realbyte persistence is irrelevant.
- **PFETL enhancement:** evidence BLOB retention, coordinated snapshots, stronger security, Windows read-only companion, future SMS-as-evidence.
- **Omitted:** unused legacy machinery with no useful underlying capability, unless later requested.

## Confirmed forensic facts
From the supplied production snapshots:
- Money Manager uses SQLite schema version 19.
- Stable UIDs are pervasive.
- `DO_TYPE=7` is confirmed by Shan as opening balance and is excluded from income, expense and transfer semantics.
- transfers are persisted as paired transaction records (`DO_TYPE=3` and `DO_TYPE=4`) linked through transfer identity; this mechanism is preserved for parity.
- transfer fees are separately linked expenses.
- historical category references may outlive currently visible category rows.
- photo rows reference external files; PFETL replaces that weakness with retained evidence bytes.

## Document map
- `01-product-and-parity-contract.md`
- `02-financial-domain-and-storage.md`
- `03-evidence-and-provenance.md`
- `04-snapshot-drive-and-recovery.md`
- `05-security-architecture.md`
- `06-android-application-and-automation.md`
- `07-windows-read-only-companion.md`
- `08-ux-and-analytics-parity.md`
- `09-migration-and-reconciliation.md`
- `10-core-integration-boundary.md`
- `11-technology-validation-gate.md`
- `12-architecture-acceptance-checklist.md`
- `13-money-manager-forensic-evidence-baseline.md`

## Implementation relationship
Every implementation phase contains an `Authoritative B0 references` section linking back to the exact B0 decisions it implements. Agents should read only the linked B0 files plus B0 README unless a cross-cutting question requires another B0 section.

## Freeze exit gate
Implementation documents may be generated only after:
- all documents in this pack are accepted;
- unresolved architecture questions in the acceptance checklist are explicitly closed;
- the Kotlin/Compose spike proves the two-database evidence/snapshot/read-only path and platform security primitives;
- no implementation phase is required to invent a core financial or persistence rule.
