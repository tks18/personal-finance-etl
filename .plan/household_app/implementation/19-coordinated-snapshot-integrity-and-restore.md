# Phase 19 — Coordinated Snapshot, Integrity and Restore

**Milestone:** M5 — Recovery + Windows  
**Role:** implementation sprint and agent handoff contract  
**Primary objective:** Make household.db and household_evidence.db one recoverable unit with deterministic integrity validation and evidence reproduction.

## Authoritative B0 references
Read these before editing. They are normative for this phase:
- [`../b0/04-snapshot-drive-and-recovery.md`](../b0/04-snapshot-drive-and-recovery.md)
- [`../b0/03-evidence-and-provenance.md`](../b0/03-evidence-and-provenance.md)
- [`../b0/05-security-architecture.md`](../b0/05-security-architecture.md)

If repository evidence or this phase appears to contradict a linked B0 decision, **STOP**. Do not reinterpret the architecture locally.

## Phase-specific authority
Implement the coordinated recovery unit: quiesce Household writes, create consistent copies of both SQLite stores, integrity-check/hash them, bind them in one manifest/container, restore them together, and prove evidence reconstruction after restore.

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
Phase 18 completed and committed.

Before editing, inspect the repository and confirm the expected modules/source sets from prior phases exist and all prior verification commands pass. If the repository materially differs, **STOP** and report the mismatch instead of reconstructing missing phases from this document.

## Required implementation
- process-wide Household write gate
- safe SQLite snapshot copies of both stores
- SQLite integrity checks
- snapshot manifest
- database SHA-256 binding
- snapshot format version
- encryption/package layer
- restore staging
- schema compatibility checks
- cross-store evidence-link validation
- atomic replacement/rollback
- restore evidence reconstruction test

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
- Never restore only one database.
- Never snapshot live loose files without supported SQLite snapshot/checkpoint semantics.
- Android remains the sole authoritative writer.
- Windows remains read-only by construction.
- Household databases remain independent of PFETL Core persistence.

## Kotlin / Platform Concepts Used
write gates/mutexes, SQLite backup/checkpoint semantics, manifests, authenticated encryption boundary.

The implementing agent should briefly explain these constructs in code review/handoff notes when they are first introduced, using the Household implementation as the example.

## Test and verification contract
- Verify restore staging.
- Verify schema compatibility checks.
- Verify cross-store evidence-link validation.
- Verify atomic replacement/rollback.
- Verify restore evidence reconstruction test.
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
Phase 19 passes only when:
- every Required implementation item is present or explicitly demonstrated unnecessary by repository evidence;
- tests for the new behavior pass;
- Android/Windows roles remain intact;
- the repository is buildable and committable;
- no TODO defers a correctness requirement owned by this phase;
- the resulting repository state is sufficient for Phase 20 without architectural invention.

## Phase-end handoff
Record in the implementation PR/agent summary:
1. files/modules created or changed;
2. schema/migration version changes;
3. commands executed and results;
4. financial/evidence invariants proven;
5. platform gates not executable in the current environment;
6. any deliberate deviations from this phase file and their approved rationale.

## Recovery acceptance scenario
Create financial state plus attached evidence, snapshot both stores, destroy/replace the live test stores, restore the snapshot, reconcile financial state, reconstruct evidence and prove original SHA-256. Tamper with either database copy and prove manifest validation refuses restore.
