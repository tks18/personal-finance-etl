# Phase 04 — Analytics Studio Unified Financial Evidence

## Objective

Complete Initiative A by turning Analytics Studio into the read-only browser for **all retained PFETL financial evidence**: existing analytical pipeline files plus new Vault documents.

The user-facing workspace is **Documents**. Internally, its read model is evidence-family agnostic.

## Repository baseline

PFETL Analytics Studio 1.1.3 plus Core Phases 01–03.

## Locked architecture

```text
Pipeline evidence                         Vault documents
cp_file_registry                          cp_documents
cp_file_payloads                          cp_document_metadata
cp_artifact_run_events                    cp_document_payloads
        |                                         |
        +------------------+----------------------+
                           |
                    Studio read model
                           |
                      Documents page
```

Do not merge Core tables to simplify Studio.

Evidence kinds:

```text
PIPELINE_ARTIFACT
VAULT_DOCUMENT
```

## Workstream 1 — Unified evidence DTOs

### Add

Prefer a focused vertical slice:

```text
src/pfetl_analytics_studio/analytics/documents_models.py
src/pfetl_analytics_studio/analytics/documents_queries.py
src/pfetl_analytics_studio/analytics/documents.py
```

Use naming consistent with existing Household/Investments/Operations slices.

Core DTO concept:

```text
EvidenceRecord
  evidence_kind
  evidence_id
  payload_id/file_id
  file_name
  relative_path
  category
  document_type/file_type
  source_id
  status
  sha256
  byte_size
  document_date
  period_start/end
  calendar_year
  financial_year
  first_seen_at
  last_seen_at
  last_changed_at
  payload_available
```

Fields not applicable to one evidence family remain null/empty. Do not fabricate Vault semantics for pipeline files or vice versa.

Add typed filter/search contracts rather than passing unstructured dictionaries.

## Workstream 2 — Query layer

### Existing gateway

`data/control_plane_reader.py` already guarantees:

- SQLite `mode=ro`;
- `PRAGMA query_only = ON`;
- busy timeout;
- parameterized fetch methods;
- table-existence checks;
- typed data-access exceptions.

Use it unchanged unless a generic streaming helper must be added.

### Pipeline evidence query

Query `cp_file_registry` without selecting `cp_file_payloads.file_bytes`.

Map analytical fields into the unified record while retaining `PIPELINE_ARTIFACT` identity.

### Vault evidence query

Query `cp_documents` and only metadata required for catalog display. Dynamic metadata should be loaded:

- on detail request; or
- through a bounded aggregation/query when filtering/search requires it.

Never join BLOB bytes into list/search queries.

### Unified search

Search V1 is metadata search, not document-content search.

Pipeline predicates may include:

- `file_name`;
- `relative_path`;
- `file_category`;
- `file_type`;
- `sync_status`.

Vault predicates may include:

- `file_name`;
- `relative_path`;
- `category`;
- `document_type`;
- `source_id`;
- canonical year/FY/date fields;
- dynamic metadata key/value text.

Use parameterized SQL. Clamp limits/pagination consistent with Studio patterns.

### Filters

At minimum:

```text
Evidence kind
Category
Type
Source
Status
Calendar year
Financial year
Search
```

Options are discovered from stored rows. There must be no Banking/Insurance/Income Tax enum or if/elif logic.

## Workstream 3 — Payload access and download

### Existing pipeline implementation

`analytics/operations_queries.py::stream_source_payload_to_file()` already:

- checks table availability;
- resolves filename from registry;
- opens a read-only Control Plane connection;
- locates BLOB rowid/length;
- streams BLOB chunks with `sqlite3.Connection.blobopen()`;
- writes to a temporary file without full-RAM load.

`ui/downloads.py::trigger_file_download()` already:

- registers one FastAPI download route;
- issues TTL-backed random tokens;
- serves a local file with `FileResponse`;
- triggers browser download reliably.

### Implementation direction

Generalize the streaming primitive so it can stream either:

```text
cp_file_payloads.file_bytes keyed by file_id
cp_document_payloads.file_bytes keyed by payload_id
```

Do not duplicate two large BLOB streaming implementations if a small safe generic helper can express table/column/key after identifier validation.

Security rule: table/column names are internal constants, never user-provided identifiers.

### Download Original

Guaranteed for both evidence kinds when retained payload exists.

Filename comes from the logical evidence record, not from payload ID.

## Workstream 4 — Preview

V1 preview is opportunistic and bounded.

Support only formats that are cheap and safe with current browser/NiceGUI capabilities, likely:

- PDF;
- common images;
- text.

For unsupported types:

```text
Preview unavailable
[ Download Original ]
```

Do not add conversion, OCR, spreadsheet rendering or external preview services.

All previews remain local.

## Workstream 5 — Documents navigation and shell

### Modify

- `context.py`
- `app.py`
- `pages/__init__.py` if required by current conventions

### Add

`pages/documents.py`

Register:

```text
route_id = documents
path = /documents
label = Documents
requires_warehouse = False
```

Import/render it in `app.py` alongside current route renderers.

Do not make Documents depend on DuckDB warehouse availability. A locked analytical warehouse should not erase the ability to inspect committed SQLite evidence.

Ensure global analytical period/filter toolbar behavior does not misleadingly apply to Documents. Documents owns its own evidence filters.

## Workstream 6 — Documents page UX

Recommended information architecture:

```text
Documents

[ Search financial evidence... ]

Evidence: [ All | Pipeline Files | Vault Documents ]
Category [All]  Type [All]  Source [All]  Period [All]  Status [All]

Browse / Results
```

### Virtual browser

Generate hierarchy from stored metadata, not physical folders.

For Vault:

```text
Category -> Document Type -> best available Year/FY
```

For pipeline evidence, use the closest truthful hierarchy based on existing category/type metadata. Do not pretend pipeline categories are Vault document types.

The UI may offer a unified result list alongside a virtual browse tree if that is simpler with NiceGUI.

### Detail drawer/dialog

Universal section:

- evidence kind;
- filename/path;
- hash;
- size;
- status;
- first/last seen/change timestamps;
- payload availability.

Pipeline-specific section:

- analytical category/type;
- sync status;
- artifact events/provenance link/details.

Vault-specific section:

- source;
- category/type;
- canonical period;
- dynamic metadata;
- document lifecycle.

Actions:

- Preview when supported;
- Download Original;
- Copy Hash if cheap/useful;
- provenance inspection.

No edit/delete actions.

## Workstream 7 — Operations Vault run integration

### Modify

- `analytics/operations_models.py`
- `analytics/operations_queries.py`
- `analytics/operations.py`
- `pages/operations.py`

Add `run_kind` (`ANALYTICAL` | `VAULT`) to `OperationRunRecord`.

Add optional `run_kind` to `RunHistoryFilter`.

Update `query_cp_runs_with_sync()` (and add `query_cp_vault_runs()`) to:

- query `cp_runs` + `cp_run_sync_summaries` for `ANALYTICAL` runs;
- query `cp_vault_runs` (and `cp_vault_run_failures` for failure counts/details) for `VAULT` runs when `cp_vault_runs` exists;
- remain defensively compatible with older pre-Initiative databases where `cp_vault_runs` does not exist;
- filter by `run_kind` when requested without assuming Vault runs have analytical sync summaries or `cp_runs` columns.

Update service cache keys to include run kind.

Operations UI gets an All / Analytical / Vault filter or equivalent.

Do not create a Vault Operations page.

## Workstream 8 — Catalog compatibility

`data/catalog.py` currently describes Control Plane surfaces including `cp_file_registry` and `cp_file_payloads` and labels payloads as retained raw evidence bytes/on-demand download.

Update catalog surface definitions for the new Vault tables (`cp_documents`, `cp_document_metadata`, `cp_document_payloads`, `cp_vault_runs`, `cp_vault_run_failures`) if the catalog intentionally inventories Control Plane tables. Preserve the rule that payload tables are inspectable as schema surfaces but BLOB bytes are not casually previewed.

If the Explorer exposes the expanded Control Plane universe, update expected surface counts/tests from implementation facts rather than hardcoding the old 82 count blindly.

## Workstream 9 — Tests

Follow existing patterns in:

- `tests/data/test_control_plane_reader.py`
- `tests/test_operations_forensics.py`
- `tests/test_tray_and_streaming.py`
- `tests/pages/test_pages_shell.py`
- `tests/data/test_catalog_compatibility.py`

Required tests:

### Read model

1. pipeline-only database returns pipeline evidence;
2. Vault-only fixture rows return Vault evidence;
3. combined query returns both kinds;
4. arbitrary new category/type appears automatically;
5. search across pipeline filename/category;
6. search across Vault filename/category/type/source/metadata;
7. evidence-kind/category/type/source/period filters;
8. metadata keys/values are dynamically surfaced;
9. list/search SQL does not select BLOB columns.

### Payload

10. pipeline payload download still works;
11. Vault payload download works;
12. large Vault BLOB streams via `blobopen` without full-RAM result;
13. missing payload produces bounded diagnostic;
14. duplicate logical documents can download the same content-addressed payload with their own filenames;
15. browser download uses existing hardened route.

### UI/shell

16. Documents route appears and renders;
17. route works with DuckDB locked/unavailable when Control Plane is available;
18. empty state is useful;
19. unsupported preview falls back to download;
20. no editing controls exist;
21. virtual hierarchy is metadata-driven.

### Operations

22. run-kind field maps correctly;
23. analytical filter returns analytical runs;
24. Vault filter returns Vault runs;
25. Vault runs do not require analytical sync summary;
26. old/compatibility fixture behavior remains intentional.

### Security/read-only

27. Control Plane remains query-only;
28. no document UI path issues write SQL;
29. payload table/column identifiers cannot be user-controlled;
30. temp/download paths use existing safe helpers.

## Future knowledge-layer seam

Document in code comments/docs only where useful. Do not implement.

The future derived layer should reference stable evidence identity:

```text
artifact_id/document_id + payload_id
  -> extraction record
  -> page/section provenance
  -> chunks
  -> embedding model/version
  -> vector index
  -> AI retrieval
```

Original retained payload remains canonical evidence; OCR/text/vector material is rebuildable derivative state.

## Initiative acceptance test

With Core already containing:

- existing pipeline files;
- Vault Banking documents;
- a newly configured `Income Tax / Form 16` source;

Studio Documents must:

1. show Pipeline Files and Vault Documents together;
2. filter either family independently;
3. search pipeline files by existing metadata;
4. search Form 16 by Vault metadata;
5. create Income Tax/Form 16 browse hierarchy without code-specific taxonomy;
6. inspect provenance/metadata;
7. stream/download originals;
8. show Vault runs in Operations;
9. remain read-only;
10. work without any DuckDB document tables.

Repeat with `Alien Finance / Martian Tax Certificate`. It must appear without Studio code changes.

## Definition of done

Phase 04 and Initiative A are complete when Analytics Studio is the unified, metadata-driven, read-only financial evidence browser for both existing pipeline artifacts and Vault documents, with reliable payload access and no OCR/vector/AI scope creep.

## Suggested semantic commit groups

1. unified evidence models/queries/service + fixtures.
2. Documents route/page + filters/detail/preview/download.
3. Operations run-kind/catalog compatibility + regression tests.
