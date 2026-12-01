# 01 - Product and Parity Contract

## Product boundary
PFETL Household replaces Money Manager for Shan's household transactional workflow. It is not PFETL Core, Analytics Studio, a generic accounting package, or a collaborative household service.

### Android
Full authoritative application:
- transaction entry/edit/delete;
- accounts/cards/groups;
- categories/subcategories;
- paired transfers and fees;
- opening balances;
- budgets;
- currencies;
- tags;
- templates/bookmarks;
- automation;
- search/filter/calendar/statistics;
- evidence attachment/reproduction;
- Money Manager migration;
- security;
- snapshot/backup/restore and Google Drive publication.

### Windows
Read-only companion:
- dashboards and account views;
- transaction/search/filter/calendar views;
- income/expense/yearly analytics;
- budget/statistical views;
- evidence inspection/reproduction;
- snapshot provenance/health.

No create/edit/delete financial actions exist on Windows.

## Parity rule
Initial financial mechanics reproduce Money Manager behavior before PFETL-specific redesign.

### Preserve exactly where confirmed
- stable financial identities;
- account/group behavior;
- income and expense semantics;
- paired transfer records and transfer linkage;
- transfer-fee linkage;
- opening-balance semantics (`DO_TYPE=7` migration source), excluded from income/expense/transfer reporting;
- hierarchical categories;
- historical category identity behavior;
- credit-card billing/settlement behavior;
- installments;
- budgets and overrides;
- currency behavior;
- hide/rearrange/include-in-total behaviors;
- calendar/weekly/monthly/summary and Stats experiences relied upon by Shan.

## Improve without changing behavior
PFETL may add stronger types, relational constraints, indexes, explicit services, deterministic tests and lifecycle validation if observable financial behavior remains compatible.

## New PFETL capabilities
- arbitrary transaction evidence, not limited to photos;
- canonical raw-byte retention;
- evidence deduplication by content hash;
- coordinated semantic+evidence snapshots;
- automatic Google Drive publication;
- Windows read-only companion;
- stronger security;
- future SMS evidence/candidate transaction flow.

## Explicitly not required for parity
Unused Realbyte implementation tables do not need physical clones merely because they exist. `MESSAGEMACRO2` and `SMS_RAW_READ` are not schema-parity requirements. Recurrence/templates/tags should reproduce useful behavior with clean Household-native implementations.
