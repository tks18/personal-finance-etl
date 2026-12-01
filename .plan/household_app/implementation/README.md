# PFETL Household — Authoritative Implementation Program

## Status
Implementation authority for the greenfield PFETL Household program after the canonical B0 specification and technology validation. This pack is designed for human or AI-agent implementation.

**Minimum context for an implementation agent:**
1. this README;
2. the active phase file;
3. the B0 files linked by that phase;
4. the repository at the phase starting state.

Do **not** feed every historical planning draft to the agent. The sibling [`../b0/README.md`](../b0/README.md) and its linked canonical files supersede earlier B0 drafts and the conversation where they conflict.

## Authority hierarchy
When sources disagree, use this order:
1. **Current repository state** for facts about what has already been implemented.
2. **Canonical B0 specification** for product, parity, financial, persistence, security, recovery and platform decisions.
3. **Active implementation phase** for the scoped work to perform now.
4. Earlier phases for historical intent only; completed repository state wins.
5. Conversation/history and superseded B0 drafts are non-authoritative.

A repository implementation that violates B0 is not automatically accepted merely because it exists. The agent must surface the contradiction rather than normalize it.

## Agent context-loading recipe
For Phase N, provide the agent the repository plus:
- `implementation/README.md`;
- `implementation/NN-....md`;
- every file listed under that phase's `Authoritative B0 references`.

This is intentionally bounded. It gives the agent enough architecture to reason correctly without flooding its context with 40 planning files.

## Traceability rule
Every PR/agent handoff must state which B0 decisions were implemented or preserved. For financial or evidence-sensitive changes, cite the relevant invariant by document/section in the handoff. This creates a durable chain:

```text
Money Manager / product evidence
        ↓
Canonical B0 decision
        ↓
Implementation phase
        ↓
Repository code + migration + tests
        ↓
Phase handoff evidence
```

## Product target
PFETL Household replaces the user's Money Manager workflow while preserving the confirmed financial mechanics before deliberate PFETL-native evolution.

- **Android** is the complete authoritative writer.
- **Windows** is a structurally read-only companion.
- `household.db` owns financial/domain truth.
- `household_evidence.db` owns retained evidence bytes and provenance.
- both SQLite databases form one coordinated recovery unit.
- Google Drive receives completed encrypted snapshots, never live SQLite files.
- PFETL Core remains a separate downstream analytical system and consumes Household only through a versioned first-party read contract.

## Frozen stack
- Kotlin
- Kotlin Multiplatform
- Compose Multiplatform
- SQLite
- SQLDelight
- Kotlin Coroutines + Flow
- kotlinx.serialization
- Android WorkManager
- Android BiometricPrompt + Android Keystore
- Windows UserConsentVerifier/Windows Hello interop where supported
- Windows DPAPI or equivalent OS-backed protection
- Google Drive API with resumable upload

## Non-negotiable financial invariants
1. Money Manager parity precedes redesign.
2. Opening balance is compatible with confirmed `DO_TYPE=7`: affects account balance, never income/expense/transfer analytics.
3. Transfers remain **paired persisted transaction records** linked by stable transfer identity during B1. Do not collapse them into one physical row.
4. Transfer fees remain separately linked expenses.
5. Historical account/category references remain interpretable after hide/archive/delete actions.
6. Android is the only mutation authority.
7. Windows cannot mutate Household financial or evidence state by construction.
8. Evidence original bytes are retained in SQLite BLOBs and must be reproducible byte-for-byte after the original source disappears.
9. `household.db` and `household_evidence.db` are restored together or not at all.
10. No Household DuckDB, no PFETL Core database reuse, no Household pipeline-run abstraction.

## Agent operating contract
Every implementation agent must:
1. Read this README and the active phase completely before editing.
2. Inspect the repository and verify the phase **Starting-state contract**. If it does not match, stop and report the mismatch.
3. Treat names introduced in later phases as nonexistent. Do not pre-build future phases unless the active phase explicitly creates a seam.
4. Preserve all locked invariants above.
5. Prefer explicit Kotlin types, immutable domain values, narrow interfaces, deterministic SQL and small platform adapters.
6. Add tests with the implementation, not as a later cleanup pass.
7. Run the phase verification commands and record failures accurately.
8. Never silently substitute libraries, database engines, transfer semantics, security mechanisms or platform roles.
9. If a STOP condition occurs, stop implementation and report evidence, options and impact. Do not improvise around an architectural gate.
10. Leave the repository buildable, testable and committable at phase end.

## Greenfield grounding rule
This repository does not exist before Phase 01. Therefore phase plans are grounded in two authorities:
- the frozen Household architecture and Money Manager archaeology;
- repository state explicitly created by completed earlier phases.

A phase may name a path as **CREATE**. It may name an existing path as **MODIFY** only when a prior phase guarantees that path or when repository inspection confirms it. Agents must adjust exact filenames to the scaffold generated by the frozen KMP/Compose versions while preserving module ownership and dependency direction.

## Planned repository shape
The exact Gradle scaffold is established in Phase 01, but the intended ownership is:

```text
pfetl-household/
├── gradle/ + Gradle wrapper/version catalog
├── shared/ or composeApp common source set
│   └── commonMain
│       ├── domain/
│       ├── application/
│       ├── data/
│       ├── analytics/
│       └── presentation/
├── android target source set
│   ├── security/
│   ├── background/
│   ├── drive/
│   └── platform files/
├── desktop/Windows target source set
│   ├── security/
│   ├── snapshot/
│   └── platform files/
├── sqldelight/
│   ├── household/
│   └── evidence/
└── tests/
```

Do not force this literal directory tree when the current Compose/KMP plugin scaffold uses a different conventional layout. Preserve the ownership boundaries, not stale scaffolding syntax.

## Milestones and phases
| Milestone | Phases | Exit meaning |
|---|---:|---|
| M0 Bootstrap & Learn | 01–03 | Both platforms build; persistence stack is proven and frozen |
| M1 Financial Kernel | 04–07 | Accounts and core Money Manager transaction mechanics work |
| M2 Money Manager Parity | 08–12 | Cards, installments, budgets, search and operational analytics work |
| M3 Evidence & Automation | 13–15 | Evidence is durable/reproducible and Android automation works |
| M4 Android Product | 16–18 | Android is a complete secure daily-use application |
| M5 Recovery + Windows | 19–21 | Coordinated recovery, Drive publication and read-only Windows work |
| M6 Migration & Parity Gate | 22–24 | Real history reconciles; Core integration and production cutover complete |

## Kotlin learning policy
Kotlin is learned **through the real implementation**. Every phase includes a `Kotlin / Platform Concepts Used` section. Agents should explain unfamiliar constructs in the phase context, but must not replace implementation with generic tutorials. Prefer comparisons to familiar Python concepts only when they clarify ownership, typing, async behavior or state.

## Testing hierarchy
- pure common/domain unit tests for financial invariants;
- SQLDelight database and migration tests;
- application/use-case tests;
- Compose UI/state tests where valuable;
- Android instrumentation tests for platform behavior;
- Windows/JVM integration tests for read-only behavior;
- reconciliation tests against migration fixtures;
- snapshot/evidence integrity tests.

Financial tests use exact decimal/minor-unit semantics chosen in the schema. Floating-point money is prohibited.

## Release discipline
Phases are implementation units, not necessarily public releases. Milestone exits are natural version/release checkpoints. Keep commits semantically grouped: not one giant phase commit and not one commit per file. Conventional/semantic commit tooling may be introduced in Phase 01 if the repository supports it cleanly.

## Explicitly deferred beyond B1
- OCR and document text extraction;
- embeddings/vector database/RAG;
- AI financial search;
- iOS/macOS/Linux/Web;
- multi-writer synchronization;
- Household DuckDB;
- redesign of paired transfers after parity;
- generic enterprise document management.

## Program completion
B1 is complete only after Phase 23 certifies Money Manager financial/experience parity with no unexplained reconciliation delta and Phase 24 proves PFETL Core/Studio downstream compatibility plus safe production cutover.
