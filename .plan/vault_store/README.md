# Initiative A — PFETL Financial Evidence Vault

## Implementation authority

This plan is grounded in the uploaded implementation baselines:

- PFETL Core **12.2.2**
- PFETL Analytics Studio **1.1.3**

The repositories are the implementation authority. This planning pack is the implementation contract for Initiative A. If implementation discovers a repository fact that contradicts this plan, stop and reconcile the plan rather than silently inventing a third architecture.

Use this README together with the active phase file. No conversation history should be required to implement the initiative.

## Outcome

Initiative A extends PFETL from an analytical evidence pipeline into a broader local financial evidence system without turning document storage into another analytical pipeline.

After completion, PFETL Core can discover, fingerprint, retain, catalog, recover, and report arbitrary configured financial documents. Analytics Studio exposes one read-only **Documents** workspace that searches and browses both:

1. existing pipeline evidence from `cp_file_registry` / `cp_file_payloads`; and
2. new Vault documents from the document registry / document payload store.

Adding a future document family is configuration-only:

```text
Settings
  -> add document source
  -> path + category + type + optional metadata/period rules
  -> Vault Sync
  -> Core persists it
  -> Studio discovers it automatically
```

A new category/type must not require Python changes, a database migration, a DuckDB change, or a Studio release.

## Architectural boundary

```text
                         PFETL Core
                             |
             +---------------+---------------+
             |                               |
      Analytical workflow               Vault workflow
             |                               |
 categorize_statement_files()        configured sources
             |                               |
       FileSyncService                 VaultSyncService
             |                               |
      cp_file_registry                  cp_documents
      cp_file_payloads          cp_document_metadata
                               cp_document_payloads
             |                               |
             +---------------+---------------+
                             |
                    SQLite Control Plane
                    Raw_Documents.sqlite
                             |
             +---------------+---------------+
             |                               |
      analytical pipeline              Analytics Studio
   Bronze -> Silver -> Gold            read-only evidence
                                             |
                                      Documents workspace
                                      pipeline + Vault
```

### Locked boundaries

- Vault is a **separate run**. It is not inserted into `pfetl run`.
- Vault never writes DuckDB, Bronze, Silver, Gold, or analytical metadata.
- Pipeline artifacts remain in the existing analytical registry. Do not merge `cp_file_registry` and `cp_documents`.
- Studio unifies the two evidence families at the read-model/UI layer.
- Vault uses the existing SQLite Control Plane file and the existing `pipeline.lock`.
- Vault uses existing observability. Do not add another logger.
- Existing coordinated snapshot/restore remains the recovery system.
- FinancialRules are not required for Vault execution. Vault uses Settings only.

## Current implementation seams

### Core

| Concern | Existing authority | Initiative A use |
|---|---|---|
| Settings | `config/settings.py` | add document-source contracts |
| TOML persistence | `infrastructure/configuration/toml_store.py` | retain existing load/save/Save As behavior |
| Analytical discovery | `infrastructure/providers/files/locator.py` | extract only generic traversal mechanics |
| Hashing | `infrastructure/control_plane/hashing.py` | reuse streaming SHA-256 and normalization concepts |
| Analytical sync | `infrastructure/control_plane/file_sync.py` | do not reuse class; use proven incremental ideas only |
| Analytical registry | `infrastructure/control_plane/artifact_repository.py` | remain analytical-specific |
| SQLite schema | `infrastructure/control_plane/schema.py` | add Vault tables, indexes, migration and required manifests |
| SQLite lifecycle | `infrastructure/control_plane/connection.py` | schema version bump; existing savepoint/transaction primitives |
| Run persistence | `infrastructure/control_plane/run_repository.py` | add run kind and run-kind-aware stale recovery |
| Control Plane facade | `infrastructure/control_plane/facade.py` | compose document repository/sync without changing analytical semantics |
| Composition | `bootstrap/container.py` | construct Vault application service through existing DI root |
| Application facade | `application/facade.py` | expose Vault sync/status to CLI/Desktop |
| CLI parser | `presentation/launcher.py` | add nested `vault sync` / `vault status` |
| CLI handlers | `presentation/cli/app.py` | render Vault outcomes/status |
| Desktop state | `presentation/desktop/state.py` | add `VAULT_SYNCING` and exclusive-operation rules |
| Background work | `presentation/desktop/background_tasks.py` | execute Vault off Tk main thread |
| Run UI | `presentation/desktop/run_tab.py` | add first-class Vault strip/action/status |
| Settings UI | `presentation/desktop/settings_tab.py`, `config_editor.py` | add bounded nested document-source editor |
| Doctor | `application/operator.py` | dynamic source/schema checks |
| Recovery | `infrastructure/recovery/backup.py`, `restore.py` | verify Vault rows/BLOBs round-trip automatically |
| Observability | `contracts/observability.py`, `infrastructure/observability/*` | add bounded Vault vocabulary through existing emitter/sinks |

### Studio

| Concern | Existing authority | Initiative A use |
|---|---|---|
| SQLite gateway | `data/control_plane_reader.py` | reuse strict `mode=ro`, `query_only`, parameterized access |
| Operations DTO/query/service | `analytics/operations_models.py`, `operations_queries.py`, `operations.py` | extend run-kind filtering; reuse pipeline evidence patterns |
| Payload streaming | `analytics/operations_queries.py` | generalize `blobopen` streaming to Vault payloads |
| Browser download | `ui/downloads.py` | reuse tokenized file-backed download route |
| Navigation | `context.py` | register Documents as `requires_warehouse=False` |
| Route rendering | `app.py` | import/render Documents and keep analytical toolbar out of its way |
| Operations UI | `pages/operations.py` | expose analytical/Vault run filtering, not a second ops subsystem |
| Tests | `tests/data/test_control_plane_reader.py`, `test_operations_forensics.py`, `test_tray_and_streaming.py`, `pages/test_pages_shell.py` | mirror read-only, query, streaming and shell patterns |

## Why analytical discovery is not the Vault engine

`infrastructure/providers/files/locator.py` currently:

1. recursively globs `**/*.*`;
2. normalizes backslashes to `/`;
3. excludes `~` temporary files;
4. accepts only `.xlsx` in `_match_category()`;
5. maps paths to `stock_pl`, `mf_holdings`, `stock_orders`, `mf_orders`, `us_stock_transactions`;
6. enforces required analytical categories in strict mode.

Only traversal, normalization and temporary-file exclusion are generic. The classifier and required-category validation remain analytical.

Phase 1 should extract a small generic filesystem primitive into the filesystem/provider layer and keep `categorize_statement_files()` behavior unchanged by composing that primitive.

## Why `FileSyncService` is not reused

`infrastructure/control_plane/file_sync.py` is coupled to analytical semantics:

- input is category-mapped statement files;
- it owns full-replace category behavior;
- it drives `ArtifactRepository`;
- artifact states include `PENDING_BRONZE` and `SYNCED`;
- downstream behavior expects Bronze ingestion/convergence;
- analytical rename and affected-table semantics are part of its lifecycle.

Vault needs its own synchronization service. Reuse low-level hashing/path helpers and transaction patterns, not the analytical service class or its state machine.

## Identity model

Three identities must remain distinct.

### Source identity

`DocumentSourceSettings.id` is user-controlled, stable and unique within Settings.

### Document identity

A logical document is identified by configured source plus normalized relative path:

```text
document_id = SHA256(source_id + ":" + normalized_relative_path)
```

Do not use the absolute configured root in identity. Moving a source root and updating Settings must not turn every document into a new logical record.

### Payload identity

Exact retained bytes are content-addressed:

```text
payload_id = SHA256(file bytes)
```

Multiple logical documents may reference one payload. A logical document may later point to a different payload when its bytes change.

## Persistence model

The current SQLite schema is version **3** (`SQLiteManager.SCHEMA_VERSION = 3`). Initiative A must bump the schema version and use the existing explicit migration pattern in `schema.py`.

### `cp_documents`

Canonical document fields. Final SQL types/names should follow existing SQLite conventions, but the semantic contract is:

```text
document_id PK
source_id
category
document_type
file_name
relative_path
extension
mime_type
file_size_bytes
file_mtime_ns
sha256
payload_id FK

document_date
period_start
period_end
calendar_year
financial_year
assessment_year

status                  ACTIVE | MISSING
first_seen_run_id
first_seen_at
last_seen_run_id
last_seen_at
last_changed_run_id
last_changed_at
```

Required uniqueness: `(source_id, relative_path)`.

Indexes should support category/type/source/status/period/search-oriented reads without indexing BLOBs.

### `cp_document_metadata`

Dynamic source metadata:

```text
document_id FK
metadata_key
value_text
value_type
PRIMARY KEY(document_id, metadata_key)
```

V1 value types should stay deliberately small: `text`, `integer`, `decimal`, `boolean`, `date`. Values are canonically serialized into `value_text`.

Do not create columns such as `bank`, `broker`, `employer`, `policy_number`, etc.

### `cp_document_payloads`

Content-addressed retained bytes:

```text
payload_id PK
sha256 UNIQUE
byte_size
file_bytes BLOB
created_at
```

Do not retrofit `cp_file_payloads`. Existing pipeline payload identity is `file_id` and remains untouched.

### `cp_runs`

Add:

```text
run_kind TEXT NOT NULL DEFAULT 'ANALYTICAL'
```

Existing rows become analytical by default. Vault runs use `VAULT`.

The existing `commit_state` models cross-store analytical commit. Vault must not pretend DuckDB participated. Introduce an explicit neutral value such as `NOT_APPLICABLE` in the lifecycle contract and use it for Vault runs. Do not overload `FULLY_COMMITTED`.

Stale-run recovery in `RunRepository.recover_stale_runs()` must become run-kind aware. A crashed Vault run cannot be promoted to `RECOVERY_REQUIRED` because it has no cross-store split-commit condition.

## Document lifecycle

V1 document lifecycle is intentionally tiny:

```text
ACTIVE
MISSING
```

If a source file disappears, retain the registry row and retained payload and mark it `MISSING`. A Vault must not erase evidence because the source folder was accidentally cleaned.

If the file returns, transition it back to `ACTIVE`.

No historical document-version subsystem is built in Initiative A. If bytes at the same logical document path change, update the document to the new content-addressed payload and record `last_changed_*`. Old unreferenced payload cleanup is out of scope unless implementation proves a trivial safe garbage-collection rule is necessary; default is retention.

## Incremental synchronization algorithm

```text
acquire existing pipeline.lock
  -> open/ensure Control Plane schema
  -> start VAULT run with Settings snapshot only
  -> load enabled configured document sources
  -> for each source:
       discover candidate files
       normalize relative paths
       derive document_id
       compare registry metadata
       same size + same mtime_ns -> unchanged fast path
       otherwise -> SHA-256 bytes
       payload already exists -> reuse
       payload new -> retain BLOB
       derive configured period fields
       upsert canonical document + dynamic metadata
       mark record seen in this run
  -> after a successfully scanned source:
       previously ACTIVE records not seen -> MISSING
  -> persist source/run summary
  -> finish VAULT run
  -> close Control Plane/release pipeline.lock
```

`mtime_ns` and size are only a hashing optimization. SHA-256 remains content authority whenever the fast-path attributes change or a new file is encountered.

### Missing-source safety

If a configured source path is inaccessible, do **not** mark all its prior documents missing. Missing transitions are allowed only after a source was successfully traversed.

## Failure semantics

Vault is not analytical publication. One bad document source should not roll back successfully retained evidence from unrelated sources.

Use source-bounded persistence and aggregate the final run outcome.

Desired terminal outcomes:

```text
SUCCESS   all enabled sources completed
PARTIAL   at least one source failed but at least one completed
FAILED    Vault could not perform meaningful synchronization
```

If existing generic run status handling accepts arbitrary normalized strings, use these statuses without contaminating analytical commit semantics. Record failures through the existing failure repository with a Vault-appropriate stage/domain extension where necessary.

A per-file failure should be captured with source/document context and should not make the registry inconsistent. Never mark an unscanned remainder as missing after a traversal failure.

## Configuration contract

Add a top-level Settings section:

```toml
[documents]
enabled = true

[[documents.sources]]
id = "hdfc_statements"
name = "HDFC Statements"
path = "D:/Finance/Banking/HDFC"
category = "Banking"
type = "Bank Statement"
recursive = true
extensions = ["pdf"]

[documents.sources.metadata]
institution = "HDFC"
account = "Salary Account"

[documents.sources.period]
kind = "month"
source = "path"
pattern = "{year}/{month}"
```

Contracts:

- `id`: required, stable, unique, machine-friendly.
- `name`: optional human label; default may derive from id.
- `path`: configured source root.
- `category` / `type`: non-empty strings, never enums.
- `recursive`: boolean.
- `extensions`: normalized extension allowlist; case-insensitive; no hardcoded document family list.
- `metadata`: arbitrary scalar key/value map.
- `period`: optional small period contract.

### Period V1

Kinds:

```text
none
single_date
month
calendar_year
financial_year
assessment_year
date_range
```

Extraction sources:

```text
path
filename
fixed
```

Prefer bounded token patterns such as `{year}`, `{month}`, `{financial_year}`, `{assessment_year}`, `{date}`. Do not build a general parser DSL. If a document cannot be represented cleanly, leave canonical period fields null and retain source metadata.

## Settings UI constraint

`SettingsTab._build_editor_body()` iterates top-level `Settings.model_fields`, requires each section annotation to be a `BaseModel`, then renders each field with `ConfigFieldEditor`. `ConfigFieldEditor` handles scalar/list widgets but not `list[BaseModel]` as nested records.

Therefore Phase 3 must add a bounded document-source collection editor integrated into the existing Settings tab/save/dirty-state model. Do not build another configuration framework. Reuse existing `KeyValueDictEditor` and modal/list patterns where useful.

## Locking and concurrency

Use the existing `pipeline.lock` owned by `ControlPlane.open()` and also used by snapshot/restore.

```text
Analytical run  --+
Vault sync      --+--> same exclusive pipeline.lock
Snapshot        --+
Restore         --+
```

No concurrent writer support is required. Desktop `OperationState` must include `VAULT_SYNCING` in `is_busy()` so pipeline/snapshot/restore/Vault actions interlock.

## Observability

Use the existing `ObservabilityEvent` / emitter / forensic sink / desktop sink architecture.

Extend `EventCode` only with a small Vault vocabulary, for example:

```text
VAULT_SYNC_START
VAULT_SOURCE_SYNC
VAULT_DOCUMENT_STORED
VAULT_DOCUMENT_CHANGED
VAULT_DOCUMENT_MISSING
VAULT_SYNC_COMPLETED
```

Exact names should follow the existing enum style. Avoid one canonical event for every unchanged document. Emit source-level summary counts instead.

Do not put sensitive arbitrary metadata or full financial filenames into forensic context unless required for diagnosis. Prefer IDs, source IDs, counts, hashes and bounded safe context.

## Core operator surfaces

### CLI

Extend `presentation/launcher.py` with nested commands:

```text
pfetl vault sync   -c config.toml
pfetl vault status -c config.toml
```

No `--rules` argument.

### Desktop Run tab

Add a first-class Vault strip/card separate from the pipeline and Studio controls:

```text
Document Vault
Ready | Syncing | Attention
67 documents · 5 sources
Last sync: ...
[ Sync Vault ]
```

Execute through `BackgroundTaskRunner`; do not block Tk.

### Doctor

Extend `OperatorService.run_doctor()` with dynamic Vault checks:

- configuration parses;
- source IDs unique;
- enabled source paths accessible;
- extensions/period configuration valid;
- Vault tables exist and satisfy required columns;
- Raw Store is healthy.

A missing optional source is a warning unless configuration semantics explicitly make it fatal.

### Recovery

`SystemBackupManager` already makes an online SQLite backup copy of `Raw_Documents.sqlite` and archives it with DuckDB under the same lock. New Vault tables and BLOBs therefore join the recovery unit automatically. Add explicit round-trip tests; do not add `pfetl vault backup`.

## Studio Unified Financial Evidence

The Studio workspace remains named **Documents** for the user, but its read model is unified financial evidence.

Evidence kinds:

```text
PIPELINE_ARTIFACT
VAULT_DOCUMENT
```

Core schemas remain separate.

### Pipeline evidence

Read from existing:

- `cp_file_registry`
- `cp_file_payloads`
- `cp_artifact_run_events` for provenance when requested

### Vault evidence

Read from:

- `cp_documents`
- `cp_document_metadata`
- `cp_document_payloads`

### Universal Studio capabilities

- search;
- evidence-kind filter;
- category/type/source/status/period filters where applicable;
- metadata-driven virtual hierarchy;
- detail/provenance drawer;
- SHA-256/size/timestamps;
- preview for cheap supported formats;
- Download Original;
- no editing.

The virtual tree is generated from metadata. Do not physically reorganize Raw Store bytes.

### Search V1

Search metadata only:

Pipeline evidence:
- file name/path;
- category/type;
- status;
- existing source metadata.

Vault evidence:
- file name/path;
- category;
- document type;
- source;
- canonical period fields;
- dynamic metadata keys/values.

No OCR/full-text search in Initiative A.

### Payload access

Studio already proves the required pattern:

- `ControlPlaneReader` opens SQLite using `mode=ro`, `PRAGMA query_only = ON`, and parameterized SQL;
- `stream_source_payload_to_file()` uses `sqlite3.Connection.blobopen()` for large `cp_file_payloads` BLOBs;
- `ui/downloads.py` serves local temp/export files through a tokenized FastAPI route and triggers browser download.

Generalize this for evidence payloads. Catalog/list/search queries must never select BLOB columns.

### Navigation

Register Documents in `context.NAV_ROUTES` with `requires_warehouse=False`, import/render it in `app.py`, and avoid applying analytical global period/filter controls as though Documents were a DuckDB analytics page.

### Operations integration

Add `run_kind` to `OperationRunRecord`, `RunHistoryFilter`, `query_cp_runs_with_sync()`, service cache keys and Operations UI filters. Vault run history appears in existing Operations, not a new operational subsystem.

## Future knowledge layer: seam only

Not part of Initiative A, but identities must make this future path possible:

```text
canonical evidence payload
       -> OCR / text extraction
       -> extracted content + page/section provenance
       -> chunk registry linked to payload/document/artifact IDs
       -> embeddings
       -> vector index
       -> hybrid / semantic retrieval
       -> AI answers linked back to original retained evidence
```

The vector index is derived and rebuildable. It must never become evidence truth. No OCR, extraction, embedding, vector DB, RAG or AI-search code is added in Initiative A.

## Explicit non-goals

Initiative A does not include:

- OCR or PDF text extraction;
- embeddings/vector database;
- RAG/AI summarization/classification;
- automatic document semantic classification;
- document editing/annotation;
- cloud sync/sharing;
- arbitrary tags/workflows;
- document-version history UI;
- retention/deletion policy engine;
- physical category folders in Raw Store;
- DuckDB document tables;
- concurrent analytical/Vault writers;
- generic enterprise DMS abstractions.

## Phase map

| Phase | Outcome | Primary repository |
|---|---|---|
| [01 — Vault Foundation](01-vault-foundation.md) | contracts, discovery primitive, schema v4, repositories, identity/period model | Core |
| [02 — Vault Synchronization](02-vault-synchronization.md) | end-to-end incremental Vault run, CLI, locking, observability | Core |
| [03 — Core Operator Integration](03-core-operator-integration.md) | Settings editor, Run action/status, Doctor, recovery proof | Core |
| [04 — Studio Unified Financial Evidence](04-studio-unified-financial-evidence.md) | pipeline + Vault search/browse/download and Vault run visibility | Studio + small Core compatibility |

## Cross-phase invariants

Every phase must preserve:

1. Existing `pfetl run` output and analytical discovery behavior.
2. Existing `FileSyncService` / `ArtifactRepository` semantics.
3. Existing one-emit observability architecture.
4. Existing snapshot/restore architecture.
5. Studio read-only guarantees.
6. Dynamic category/type behavior.
7. No document BLOB reads during catalog/search/list queries.
8. No new dependency on FinancialRules for Vault.
9. No DuckDB write or schema change for Vault.
10. New document families require Settings changes only after Initiative A ships.

## Initiative acceptance scenario

The initiative is complete only when this works without code changes for the category/type:

```text
1. Add source in Settings:
   id       = form16
   path     = D:/Finance/Tax/Form16
   category = Income Tax
   type     = Form 16
   extension= pdf
   period   = financial_year from path/filename

2. Save Settings.
3. Run `pfetl vault sync` or click Sync Vault.
4. Core discovers, hashes, deduplicates, retains and catalogs the PDFs.
5. Studio Documents shows Income Tax -> Form 16 automatically.
6. Search finds the document from metadata.
7. Detail view shows identity, hash, period, source and provenance.
8. Preview works if supported; Download Original always works when payload exists.
9. Operations shows the VAULT run separately from ANALYTICAL runs.
10. Existing pipeline runs and analytical outputs are unchanged.
```

A deliberately unknown test category such as `Alien Finance / Martian Tax Certificate` must also round-trip from Settings to Vault to Studio without any registry/enum/code change.
