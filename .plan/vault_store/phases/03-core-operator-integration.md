# Phase 03 — Core Operator Integration

## Objective

Make the completed Vault workflow a native PFETL Core operator capability: editable through Settings, runnable from the Run tab without blocking Tk, visible through concise status/progress, diagnosable through Doctor, and proven to participate in existing snapshot/restore.

## Repository baseline

PFETL Core 12.2.2 plus Phases 01–02.

## Workstream 1 — Document Sources Settings editor

### Existing constraint

`SettingsTab._build_editor_body()` renders top-level `BaseModel` sections and delegates each field to `ConfigFieldEditor`. `ConfigFieldEditor` supports scalar/list controls, while `DocumentsSettings.sources` is `list[DocumentSourceSettings]`.

Do not pretend generic rendering already supports nested records.

### Modify

- `presentation/desktop/settings_tab.py`
- `presentation/desktop/config_editor.py` or a focused adjacent editor module if size/cohesion warrants it

### UX

The Documents section should present normal scalar fields plus a source collection control:

```text
[documents] Document Vault
Enabled  [on]

Sources                                      5 configured
+ Add Document Source

HDFC Statements       Banking / Bank Statement       Edit  Remove
CAS                   Investments / CAS              Edit  Remove
...
```

Editing one source opens a bounded modal/form for:

```text
ID
Name
Folder
Category
Type
Recursive
Extensions
Static Metadata
Period Kind
Period Source
Period Pattern / Fixed Value as applicable
```

Reuse existing:

- `KeyValueDictEditor` for metadata where appropriate;
- `ListEditorModal` concepts for extension lists where appropriate;
- current theme/validation/error conventions.

Do not create a generic schema-builder framework.

### Save/dirty-state integration

The source editor must participate in existing:

- `gather_settings_from_ui()`;
- Pydantic validation;
- dirty snapshot/unsaved-change protection;
- Save;
- Save As;
- reload;
- AppState active-config propagation.

When operation state is busy, source mutation/save controls are disabled consistently with existing Settings behavior.

## Workstream 2 — Desktop operation state

### Modify

`presentation/desktop/state.py`

Add:

```text
VAULT_SYNCING
```

Include it in `is_busy()`.

Add a `can_sync_vault()` helper if it improves RunTab clarity. Vault must be blocked during:

- pipeline run;
- snapshot;
- restore;
- another Vault sync;
- recovery-required state where running a new writer would be unsafe.

Existing `can_run_pipeline()`, `can_snapshot()`, `can_restore()`, and system-check behavior must treat Vault sync as exclusive.

## Workstream 3 — Run tab Vault strip

### Modify

`presentation/desktop/run_tab.py`

Current header builds:

1. config/rules + Run/Snapshot/Restore card;
2. Analytics Studio strip;
3. info box.

Add a dedicated Vault strip between primary financial controls and Studio, or another layout that preserves the conceptual separation.

Required presentation:

```text
Document Vault
● Ready
67 documents · 5 sources
Last sync: ...
[ Sync Vault ]
```

During sync:

```text
◉ Syncing
CAS · 32 / 67 checked
[ Sync Vault ] disabled
```

Do not turn Core into the document browser. Detailed evidence browsing belongs to Studio.

### Execution

Use `get_background_runner()` / `BackgroundTaskRunner.run()` so filesystem hashing and SQLite work never execute on Tk main thread.

Callbacks must marshal to UI through the existing queue/polling mechanism.

Set AppState to `VAULT_SYNCING` before dispatch and restore to READY/ATTENTION/FAILED based on result without racing other operation-state subscribers.

### Progress

Prefer bounded source/document progress from the Vault service through a typed callback/event mechanism. Do not parse log strings to derive progress.

If current application façade does not expose progress, add the smallest callback contract required rather than coupling RunTab to infrastructure.

## Workstream 4 — Status refresh

After:

- Vault sync;
- active Settings change;
- relevant system refresh;

refresh Vault summary without scanning source folders. Read persisted status/counts from Control Plane.

Do not hash files merely to render the Run tab.

## Workstream 5 — Doctor

### Modify

`application/operator.py`

Current Doctor already checks runtime/settings/database/control-plane/lock/provider concerns and explicitly expects `cp_runs`, `cp_file_registry`, `cp_artifact_run_events`.

Extend it with a Vault section/check set driven by active Settings.

Checks:

- Documents config parses;
- enabled source count;
- source IDs unique (normally guaranteed by Pydantic, still report configuration validity);
- each enabled source path accessible;
- extension allowlists valid;
- period contracts valid;
- required Vault Control Plane tables/columns available after schema initialization;
- SQLite/Raw Store health.

Do not hardcode checks for Banking/Insurance/Tax categories.

A source path unavailable at diagnostic time should normally be WARN with actionable remediation, not a claim that financial analytics are unhealthy.

## Workstream 6 — Snapshot/restore proof

### Existing architecture

`SystemBackupManager`:

- checkpoints DuckDB;
- makes an online SQLite backup copy using `sqlite3.Connection.backup()`;
- archives SQLite + DuckDB under the shared `pipeline.lock`;
- restore validates and atomically swaps the coordinated pair.

Because Vault rows and BLOBs live in the same SQLite file, no recovery code path should be added.

### Required tests

1. seed Vault document + metadata + payload;
2. create existing coordinated snapshot;
3. mutate/remove active DB state;
4. restore snapshot;
5. verify document, metadata and BLOB bytes exactly return;
6. verify analytical database pair still restores normally.

Also verify snapshot/Vault interlocking through shared lock.

## Workstream 7 — Desktop/Settings tests

Extend current broad UI test patterns in:

- `tests/test_settings_editor.py`
- `tests/test_system_and_logs.py`
- `tests/test_operational_integrity.py`

Required coverage:

- add/edit/remove document source;
- metadata key/value editing;
- period editing;
- invalid duplicate/blank fields surfaced through Pydantic/UI errors;
- Save and reload round-trip;
- dirty-state protection includes source edits;
- Vault action disabled while busy;
- pipeline/snapshot/restore disabled while Vault syncing;
- background callback returns UI to correct state;
- Vault status refresh uses persistence, not filesystem scan;
- Doctor dynamic source results;
- snapshot/restore Vault round-trip.

## UX acceptance scenario

Without editing TOML manually:

1. open Configuration -> Settings;
2. enable Documents;
3. add a source `form16`;
4. choose folder;
5. enter `Income Tax` / `Form 16`;
6. configure PDF extension and FY period;
7. save;
8. return to Run;
9. click Sync Vault;
10. see bounded progress and final counts;
11. run Doctor and see source health;
12. create/restore a normal PFETL snapshot and retain Vault evidence.

## Definition of done

Phase 03 is complete when Vault can be configured and operated entirely from PFETL Core Desktop using existing UI/state/background/recovery architecture, with no new configuration framework and no main-thread blocking.

## Suggested semantic commit groups

1. nested Document Sources editor + Settings integration.
2. AppState + RunTab Vault execution/status.
3. Doctor + recovery verification + UI/integration tests.
