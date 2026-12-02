# Phase 02 — Vault Synchronization

## Objective

Turn the Phase 01 foundation into an end-to-end, independently runnable Vault workflow with incremental synchronization, safe failure semantics, existing lock reuse, existing observability reuse, application façade integration, and the minimal CLI.

At phase end, `pfetl vault sync` and `pfetl vault status` work without touching DuckDB or requiring FinancialRules.

## Repository baseline

PFETL Core 12.2.2 plus completed Phase 01.

## Workstream 1 — Vault application service

### Add

Use the Phase 01 package:

```text
src/personal_finance_etl/application/vault/
```

Suggested responsibilities:

- typed sync result/status DTOs;
- source synchronization orchestration;
- per-source summaries;
- aggregate terminal outcome;
- no UI/CLI formatting.

A likely central service is `VaultSyncService`, but choose names consistent with current application services.

### Composition

Modify `bootstrap/container.py` to construct the Vault service from:

- parsed `Settings`;
- `ControlPlane` / document repository;
- existing observability emitter/capability required by current architecture.

Do not construct DuckDBManager or FinancialRules for Vault.

## Workstream 2 — Run lifecycle

Vault sync sequence:

```text
Settings load/validation
  -> ControlPlane.open()  # acquires existing pipeline.lock
  -> ensure_schema()
  -> documents.start_vault_run(cfg_json)  # inserts into cp_vault_runs
  -> sync configured sources (failures recorded in cp_vault_run_failures)
  -> documents.finish_vault_run(run_id, outcome, summary_counts)
  -> close/release lock
```

Settings snapshot should use `cp_settings_snapshots` via canonical JSON hashing. Rules snapshot is not used.

### Failure semantics

Source failures are isolated.

For each source:

- if source traversal cannot start, record source failure and continue;
- if one file cannot be read/hashed, record failure and continue safely where possible;
- never mark unseen prior documents MISSING unless that source traversal completed sufficiently to establish absence;
- successful sources remain committed even if another source fails.

Aggregate outcome:

```text
SUCCESS: all enabled sources completed
PARTIAL: some completed, some failed
FAILED: no meaningful synchronization completed or infrastructure failed
```

Do not use analytical two-store commit lifecycle for Vault.

## Workstream 3 — Incremental source algorithm

For each enabled `DocumentSourceSettings`:

1. discover candidates through the generic Phase 01 filesystem primitive;
2. normalize relative path;
3. derive `document_id`;
4. query existing record;
5. if new, hash bytes;
6. if known and `file_size_bytes` + `file_mtime_ns` match, treat as unchanged fast path;
7. otherwise hash bytes and compare SHA-256;
8. if payload hash is new, store content-addressed BLOB once;
9. derive canonical period fields;
10. upsert document canonical fields and dynamic metadata;
11. update first/last seen/change provenance correctly;
12. after successful source traversal, mark previously ACTIVE unseen records MISSING;
13. if a missing document returns, transition to ACTIVE.

### Changed document

Same source + relative path means same logical document. If bytes change:

```text
same document_id
new sha256/payload_id
last_changed_* updated
```

No document version-history subsystem.

### Duplicate content

Two logical documents with identical bytes reuse one `cp_document_payloads` row.

### Payload retention

Do not delete an old payload merely because one document changes. Evidence retention is safer than premature garbage collection. Payload GC is outside Initiative A.

## Workstream 4 — Vault run & failure tables (`cp_vault_runs`, `cp_vault_run_failures`)

Keep Vault runs and Vault run failures completely separate from analytical `cp_runs` and `cp_run_failures` so analytical commit-state and ISIN failure semantics remain uncontaminated:

- `cp_vault_runs`: `run_id PK`, `started_at`, `finished_at`, `status` (`STARTED`, `SUCCESS`, `PARTIAL`, `FAILED`), `application_version`, `schema_version`, `settings_snapshot_id`, `sources_total`, `sources_succeeded`, `sources_failed`, `documents_discovered`, `unchanged_count`, `new_count`, `changed_count`, `missing_count`, `payloads_stored`.
- `cp_vault_run_failures`: `failure_id PK`, `run_id FK -> cp_vault_runs(run_id)`, `source_id`, `document_id`, `stage`, `error_type`, `error_message`, `failure_domain`, `occurred_at`.
- Stale Vault run recovery marks interrupted `STARTED` rows in `cp_vault_runs` as `FAILED` and logs an `InterruptedRunError` row in `cp_vault_run_failures` without touching `cp_runs` or `RECOVERY_REQUIRED`.

The required status contract is:

```text
run_id
outcome
sources_total
sources_succeeded
sources_failed
documents_discovered
unchanged
new
changed
missing
payloads_stored
finished_at
```

Do not force analytical `actionable/synced/healed/deferred` terminology onto Vault.

## Workstream 5 — Observability

### Modify

`src/personal_finance_etl/contracts/observability.py`

Add a small EventCode vocabulary following current enum style. Keep event volume bounded.

Recommended event granularity:

- Vault run start/completion/failure;
- source start/completion/failure summary;
- new document retained;
- changed document retained;
- document transitioned missing/active when operationally useful.

Do not emit one forensic event per unchanged file.

### Existing sinks

Use the current emitter so events continue to the established consumers. Do not create a Vault logger or separate JSONL.

### Sensitive context

Do not serialize arbitrary dynamic metadata into events. Prefer:

```text
run_id
source_id
document_id
payload hash/counts
outcome
bounded error context
```

## Workstream 6 — Application facade

### Modify

`src/personal_finance_etl/application/facade.py`

Expose application-level methods such as:

```text
sync_vault(config_path) -> VaultSyncResult
get_vault_status(config_path) -> VaultStatus
```

Naming should follow existing façade style.

The façade delegates to the container/service. It must not implement synchronization logic itself.

## Workstream 7 — CLI routing

### Modify

- `src/personal_finance_etl/presentation/launcher.py`
- `src/personal_finance_etl/presentation/cli/app.py`

Parser shape:

```text
pfetl vault sync [-c CONFIG]
pfetl vault status [-c CONFIG]
```

Use nested argparse subparsers under `vault`.

`sync`:

- loads Settings only;
- runs synchronously in CLI process;
- prints bounded source/run summary;
- returns non-zero on FAILED; decide/document PARTIAL exit behavior consistently with automation needs.

`status`:

- read-only;
- reports enabled/configured sources, document counts by state, last Vault run and last outcome;
- must not fetch payload BLOBs.

Do not add document CRUD commands.

## Workstream 8 — Lock behavior

Vault must acquire the same `pipeline.lock` through `ControlPlane.open()`.

Expected behavior:

```text
analytical run active -> vault sync refuses immediately
vault sync active      -> analytical run refuses immediately
snapshot/restore active-> vault sync refuses immediately
```

Error text should describe the shared exclusive PFETL operation rather than misleadingly saying only “pipeline” where practical. Preserve compatibility where changing existing wording would be risky.

## Tests

Required scenarios:

1. empty enabled source sync succeeds with zero documents;
2. disabled Documents returns a clear no-op/status;
3. first sync stores documents/payloads;
4. second identical sync uses unchanged fast path;
5. mtime/size change with same bytes does not create duplicate payload;
6. byte change updates same logical document to new payload;
7. duplicate bytes across two paths/source records store one payload;
8. removed source file becomes MISSING only after successful traversal;
9. returned file becomes ACTIVE;
10. inaccessible source does not mark all prior rows MISSING;
11. one source failure + one source success yields PARTIAL and preserves success;
12. infrastructure failure yields FAILED;
13. Vault run is recorded in `cp_vault_runs` (not `cp_runs`) with summary counts;
14. Settings snapshot is recorded;
15. analytical run behavior remains unchanged;
16. lock collision analytical -> Vault;
17. lock collision Vault -> analytical where testable;
18. event stream uses existing observability and avoids unchanged-event flood;
19. CLI parser accepts nested commands;
20. CLI status never loads BLOB bytes.

Add an acceptance test with an unknown taxonomy:

```text
category = Alien Finance
type = Martian Tax Certificate
```

It must sync successfully without a code registry.

## Regression gates

Run full Core tests and an actual fixture pipeline run. Verify no change in:

- analytical source counts;
- `cp_file_registry` semantics;
- Bronze/Silver/Gold outputs;
- observability behavior for `pfetl run`;
- snapshot/restore behavior.

## Definition of done

Phase 02 is complete when:

```text
pfetl vault sync -c <settings>
pfetl vault status -c <settings>
```

operate end-to-end against the existing SQLite store, use the shared lock, create typed Vault run history, retain/dedupe payloads incrementally, tolerate source-local failures safely, and never open/write DuckDB.

## Suggested semantic commit groups

1. Vault service + incremental algorithm + lifecycle.
2. Observability/application façade/composition.
3. CLI + lock/status behavior + integration tests.
