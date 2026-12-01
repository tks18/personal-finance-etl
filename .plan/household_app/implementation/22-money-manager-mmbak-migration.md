# Phase 22 — Money Manager MMBAK Migration

**Milestone:** M6 — Migration & Parity Gate  
**Role:** implementation sprint and agent handoff contract  
**Primary objective:** Implement a one-time importer from the forensic schema observed in the supplied Money Manager v19 backups into the parity model.

## Authoritative B0 references
Read these before editing. They are normative for this phase:
- [`../b0/09-migration-and-reconciliation.md`](../b0/09-migration-and-reconciliation.md)
- [`../b0/13-money-manager-forensic-evidence-baseline.md`](../b0/13-money-manager-forensic-evidence-baseline.md)
- [`../b0/01-product-and-parity-contract.md`](../b0/01-product-and-parity-contract.md)

If repository evidence or this phase appears to contradict a linked B0 decision, **STOP**. Do not reinterpret the architecture locally.

## Phase-specific authority
Build the MMBAK migration adapter using the two supplied schema-v19 snapshots as evidence. Preserve opening balances, paired transfers, fees, historical references and all supported parity entities; never import private values into test fixtures/docs.

## Agent execution sequence
1. Read the program README, this phase, and the linked B0 references.
2. Inspect the repository; record the actual paths/classes/schema versions that satisfy the Starting-state contract.
3. Run the previous phase/milestone verification commands before editing.
4. Implement the smallest complete vertical slice that satisfies this phase-specific authority.
5. Add/modify migrations and tests in the same change when persistence changes.
6. Run targeted tests first, then the repository-wide gates required by this phase.
7. Compare the resulting repository against the Acceptance gate and B0 invariants.
8. Produce a handoff with repository evidence: actual files, schema versions, commands/results, deviations, and any unexecuted hardware/platform gates.

## Concrete phase deliverables
The phase is incomplete unless the repository contains demonstrable artifacts for every item in `Required implementation` and the Phase-specific authority above. Exact filenames are repository-grounded at execution time; the agent must not invent parallel abstractions when an established prior-phase seam already exists.

## Why this phase exists
This phase advances one coherent capability and deliberately avoids pulling later milestone work forward. It must finish in a buildable state. The agent should prefer a smaller complete vertical slice over speculative framework code.

## Starting-state contract
Phase 21 completed and committed.

Before editing, inspect the repository and confirm the expected modules/source sets from prior phases exist and all prior verification commands pass. If the repository materially differs, **STOP** and report the mismatch instead of reconstructing missing phases from this document.

## Required implementation
- SQLite v19 MMBAK reader
- ASSETGROUP→account groups
- ASSETS→accounts/cards
- ZCATEGORY→hierarchical categories including historical/deleted semantics
- CURRENCY mapping
- INOUTCOME type mapping
- DO_TYPE 7→opening balance
- DO_TYPE 3/4 paired-transfer preservation
- txUidFee linkage
- BUDGET/BUDGET_AMOUNT mapping
- TAG/TX_TAG where present
- PHOTO metadata import with source-byte retention only when bytes are available
- migration staging/report

## Implementation guidance
- Follow the ownership boundaries in the program README. Put financial rules in shared domain/application code; platform APIs belong behind Android/Windows adapters.
- Keep SQL explicit and migration-safe. Every schema change introduced after Phase 03 requires a forward migration plus migration test.
- Use stable identifiers independent of display names. Preserve Money Manager-compatible semantics where parity is required.
- UI state must be derived from application/domain state. Composables must not contain hidden accounting logic.
- Prefer deterministic calculations and exact money representations. Do not use binary floating point for financial amounts.

## Repository change map
At phase start, the agent must translate these ownership targets to the actual scaffold established by Phase 01/03:

- **CREATE/MODIFY shared domain/application code** only for the capability listed above.
- **CREATE/MODIFY SQLDelight schema/query files** only when this phase introduces persistence.
- **CREATE/MODIFY Android presentation/platform adapters** for authoritative write workflows introduced here.
- **CREATE/MODIFY Windows presentation/query adapters** only for read-only surfaces that are meaningful by this phase.
- **CREATE/MODIFY tests** beside the corresponding shared/platform layer.

Do not invent unrelated modules simply to mirror another PFETL repository.

## Financial / architectural invariants
- Never mutate the source .mmbak.
- Do not fabricate missing photo bytes.
- Unknown source values must be reported, not guessed.
- Android remains the sole authoritative writer.
- Windows remains read-only by construction.
- Household databases remain independent of PFETL Core persistence.

## Kotlin / Platform Concepts Used
legacy SQLite reading, staging/mapping, deterministic migration reports.

The implementing agent should briefly explain these constructs in code review/handoff notes when they are first introduced, using the Household implementation as the example.

## Test and verification contract
- Verify txuidfee linkage.
- Verify budget/budget_amount mapping.
- Verify tag/tx_tag where present.
- Verify photo metadata import with source-byte retention only when bytes are available.
- Verify migration staging/report.
- Run all existing common/unit tests and the target-specific tests touched by this phase.
- Run Android compilation/tests available in the development host.
- Run desktop/JVM compilation/tests available in the development host.
- If the phase changes SQL, run schema-from-scratch and previous-version migration tests.
- Confirm no previously passing financial invariant regresses.

## Agent STOP conditions
- A frozen architecture invariant would need to change.
- A required platform/library capability is unavailable or materially unstable.
- A financial behavior cannot be implemented without guessing an unresolved Money Manager semantic that affects the user's real history.
- Existing repository state contradicts the Starting-state contract.
- Verification reveals unexplained financial or evidence-integrity differences.

On STOP, report: evidence, failing gate, smallest viable options, and which later phases would be affected. Do not silently work around it.

## Acceptance gate
Phase 22 passes only when:
- every Required implementation item is present or explicitly demonstrated unnecessary by repository evidence;
- tests for the new behavior pass;
- Android/Windows roles remain intact;
- the repository is buildable and committable;
- no TODO defers a correctness requirement owned by this phase;
- the resulting repository state is sufficient for Phase 23 without architectural invention.

## Phase-end handoff
Record in the implementation PR/agent summary:
1. files/modules created or changed;
2. schema/migration version changes;
3. commands executed and results;
4. financial/evidence invariants proven;
5. platform gates not executable in the current environment;
6. any deliberate deviations from this phase file and their approved rationale.

## Source authority
The supplied Money Manager production backups are read-only forensic inputs. Preserve source UIDs in migration provenance where useful. Unknown or unsupported source rows go to the migration report; they are never silently dropped or reclassified.
