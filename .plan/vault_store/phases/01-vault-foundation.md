# Phase 01 — Vault Foundation

## Objective

Create the durable, typed foundation for Document Vault without yet exposing a user-facing sync command. At phase end, Core can represent document sources, discover configured files through generic mechanics, derive stable identities/periods, migrate the Control Plane safely, and persist/query documents, dynamic metadata and content-addressed payloads.

Read [README](README.md) first. Its invariants are authoritative.

## Repository baseline

PFETL Core 12.2.2.

## Why this phase exists

The current Core has excellent analytical evidence infrastructure, but its reusable boundaries stop below the analytical classifier and sync state machine:

- `infrastructure/providers/files/locator.py` hardcodes `.xlsx` and five analytical categories.
- `FileSyncService` is coupled to `PENDING_BRONZE`, full-replace categories and `ArtifactRepository`.
- `cp_file_payloads` is keyed by analytical `file_id`, so it is not a content-addressed many-documents-to-one-payload store.
- SQLite schema version is 3 and migrations/required manifests are explicit.
- `cp_runs` has no run kind and stale-run recovery assumes analytical commit semantics.

Phase 01 creates the Vault vocabulary without disturbing those paths.

## Workstream 1 — Settings contracts

### Modify

`src/personal_finance_etl/config/settings.py`

Add deliberately small models:

```text
DocumentsSettings
DocumentSourceSettings
DocumentPeriodSettings
```

Add `documents: DocumentsSettings` to `Settings` with a default factory so existing TOML files remain valid.

### Required behavior

`DocumentsSettings`:

```text
enabled: bool = false or a deliberately chosen backward-compatible default
sources: list[DocumentSourceSettings] = []
```

`DocumentSourceSettings`:

```text
id: str
name: str | optional
path: str
category: str
type: str
recursive: bool = true
extensions: list[str]
metadata: dict[str, scalar]
period: DocumentPeriodSettings | None
```

Validation must:

- reject blank IDs/category/type/path;
- normalize source IDs deterministically;
- reject duplicate IDs at the `DocumentsSettings` level;
- normalize extensions to a canonical lowercase representation;
- accept arbitrary category/type strings;
- constrain metadata values to serializable scalar types;
- reject unsupported period kinds/sources/pattern shapes early.

Do **not** introduce category/type enums.

### TOML compatibility

Use existing `Settings.from_toml()` and `TomlDocumentStore` behavior. Verify:

- old configs without `[documents]` load;
- document source arrays-of-tables load;
- Save/Save As preserves unrelated TOML content/comments according to current store guarantees;
- round-trip retains metadata and period configuration.

## Workstream 2 — Generic file discovery primitive

### Existing seam

`src/personal_finance_etl/infrastructure/providers/files/locator.py`

Current `categorize_statement_files()` performs traversal and analytical classification in one module.

### Add/modify

Prefer a small generic primitive under the existing filesystem/provider infrastructure, e.g.:

```text
src/personal_finance_etl/infrastructure/filesystem/discovery.py
```

Exact name may follow repository conventions, but ownership must be filesystem mechanics, not Vault domain semantics.

Contract:

```text
discover_files(root, recursive, extensions) -> ordered normalized file paths
```

Required mechanics:

- validate/handle source root consistently;
- recursive or immediate-child traversal;
- case-insensitive extension allowlist;
- exclude `~` temporary/lock files as current locator does;
- return normalized paths;
- deterministic ordering;
- no category knowledge;
- no document-type knowledge;
- no period parsing;
- no Control Plane access.

Refactor `categorize_statement_files()` to consume the primitive **only if this can be done with identical analytical behavior**. Regression tests must prove its five current categories and strict validation are unchanged.

Do not broaden analytical `.xlsx` matching accidentally.

## Workstream 3 — Vault identity and period mechanics

### Add

A focused Vault application/domain-neutral contract location, preferably under a new:

```text
src/personal_finance_etl/application/vault/
```

Keep filesystem and persistence mechanics in infrastructure.

Implement/test pure helpers for:

### Relative path

Calculate a normalized path relative to configured source root. Never persist the configured absolute root as logical identity.

### Document ID

```text
SHA256(source_id + ":" + normalized_relative_path)
```

Use UTF-8 and one canonical path separator/case policy. Document the Windows case-sensitivity decision and test it.

### Payload ID

Reuse `compute_file_hash()` or a lower-level shared SHA-256 helper from `infrastructure/control_plane/hashing.py` rather than adding a second hashing implementation.

Payload ID equals content SHA-256.

### Period derivation

Implement a bounded parser for configured token patterns. Output a typed canonical period result containing only fields relevant to the configured kind:

```text
document_date
period_start
period_end
calendar_year
financial_year
assessment_year
```

No general regex DSL. Fail validation for malformed configured patterns where possible; per-file non-matches should be explicit and non-destructive.

## Workstream 4 — Control Plane schema v4

### Modify

- `src/personal_finance_etl/infrastructure/control_plane/schema.py`
- `src/personal_finance_etl/infrastructure/control_plane/connection.py`
- `src/personal_finance_etl/contracts/lifecycle.py`
- `src/personal_finance_etl/infrastructure/control_plane/run_repository.py`

### Schema version

Bump `SQLiteManager.SCHEMA_VERSION` from 3 to 4.

### DDL

Add:

- `cp_documents`
- `cp_document_metadata`
- `cp_document_payloads`
- `cp_runs.run_kind`

Update:

- `REQUIRED_SCHEMA_COLUMNS`;
- `CURRENT_CONTROL_TABLES`;
- `INDEX_STATEMENTS`;
- migration functions;
- schema validation tests.

### Migration

Add an explicit `_migrate_runs` extension for `run_kind` with:

```text
TEXT NOT NULL DEFAULT 'ANALYTICAL'
```

New tables may be created by current DDL after migrations, but tests must begin from a v3-shaped database and prove `ensure_schema()` produces the v4 shape without losing existing rows.

### Indexes

At minimum plan indexes for:

- documents by `(category, document_type)`;
- documents by source/status;
- documents by financial/calendar year where useful;
- document metadata by key/value lookup;
- runs by `run_kind` in addition to existing status/commit-state indexes.

Avoid speculative indexes. Confirm with actual planned Studio predicates.

### Run kind contract

Add a typed `RunKind` (`ANALYTICAL`, `VAULT`) in an appropriate lifecycle contract module.

Extend `CommitState` with an explicit Vault-safe neutral state, preferably `NOT_APPLICABLE`.

Update `RunRepository.start_run()` to accept `run_kind` while preserving current analytical callers through a default of `ANALYTICAL`. Vault callers can pass Settings JSON and `rules_json=None`.

Update run metadata queries/DTO-like dictionaries to include run kind.

### Stale recovery

`recover_stale_runs()` currently promotes stale `COMMITTING` analytical runs to recovery-required because a cross-store split commit may exist. Make this branch conditional on `run_kind == ANALYTICAL`.

A stale Vault run must terminate as failed/interrupted with `NOT_APPLICABLE` commit state, never as cross-store recovery-required.

Do not alter analytical recovery behavior.

## Workstream 5 — Document repository

### Add

```text
src/personal_finance_etl/infrastructure/control_plane/document_repository.py
```

A single repository may own the three document tables if cohesion remains good; do not create repository-per-table ceremony.

Required operations:

- get document by ID;
- get document by source + relative path;
- list known documents for a source;
- upsert canonical document state;
- mark document active/missing;
- replace/upsert dynamic metadata atomically with document update;
- test payload existence by content hash/payload ID;
- insert payload if absent;
- retrieve payload metadata/bytes for Core tests/status if required;
- counts/status summaries used by Phase 2/3.

All writes use existing `SQLiteManager.atomic()` savepoint behavior.

Never read `file_bytes` in list/status methods.

## Workstream 6 — Control Plane composition

### Modify

`src/personal_finance_etl/infrastructure/control_plane/facade.py`

Compose `DocumentRepository` alongside existing `ArtifactRepository` and `FileSyncService`.

Do not alter `ControlPlane.active_run_id` propagation in a way that makes analytical artifact events fire for Vault documents. If document repository needs active run context, propagate it explicitly while preserving existing artifact behavior.

## Tests

Primary existing test homes are broad integration files rather than a large unit-test tree. Add focused tests where they fit current repository conventions; avoid one giant test function.

Required coverage:

1. legacy Settings loads with default Documents section;
2. document Settings TOML round-trip;
3. duplicate source IDs rejected;
4. arbitrary category/type accepted;
5. extension normalization/filtering;
6. generic discovery recursive/non-recursive behavior;
7. analytical `categorize_statement_files()` regression unchanged;
8. stable document ID under source-root relocation;
9. different source IDs produce different document IDs for same relative path;
10. payload hash identity matches bytes;
11. period parsing for every supported V1 kind/source;
12. malformed/nonmatching period behavior;
13. v3 -> v4 migration preserves existing Control Plane rows;
14. required schema manifests include all Vault columns;
15. document metadata round-trip with typed scalar serialization;
16. two documents can reference one payload;
17. list/query methods do not fetch BLOB bytes;
18. stale analytical recovery behavior unchanged;
19. stale Vault recovery does not enter cross-store recovery-required.

## Regression gates

Run the existing Core suite. Specifically protect:

- `tests/test_operational_integrity.py`
- `tests/test_pipeline_e2e.py`
- `tests/test_settings_editor.py`
- `tests/test_system_and_logs.py`

No financial output or analytical source-discovery change is acceptable.

## Definition of done

Phase 01 is complete when:

- Settings can represent arbitrary document sources;
- generic file discovery exists without analytical semantics;
- analytical discovery remains behaviorally identical;
- Control Plane upgrades safely to v4;
- run kind and neutral Vault commit semantics exist;
- Vault document/metadata/payload persistence works transactionally;
- identities and periods are deterministic;
- no CLI/Desktop/Studio Vault feature has been prematurely added.

## Suggested semantic commit groups

Use repository commit tooling. Likely groups:

1. Settings + generic discovery + pure Vault contracts/helpers.
2. Control Plane schema/run-kind migration.
3. Document repository/composition + tests.

Do not force these groups if implementation coupling proves different.
