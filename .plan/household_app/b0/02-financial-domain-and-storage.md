# 02 - Financial Domain and Storage

## Database 1: `household.db`
Owns transactional/semantic household truth.

Expected capability groups:
- accounts and account groups;
- transactions;
- transfer pairing/linkage;
- transfer-fee linkage;
- opening balances;
- categories/subcategories;
- credit-card configuration and settlement state;
- installment state;
- currencies and transaction currency facts;
- budgets and period overrides;
- tags and transaction-tag relations;
- transaction templates/bookmarks;
- automation rules/occurrences;
- household/domain settings needed for deterministic financial behavior.

The exact SQL schema is an implementation-plan deliverable after the technology spike; this freeze defines semantics and ownership.

## Transaction representation
Parity takes precedence over redesign.

### Income/expense
Use separate transaction records with explicit type semantics compatible with Money Manager migration.

### Transfers
Preserve paired transaction mechanics:
```text
from-account transfer leg  <-- transfer linkage -->  to-account transfer leg
```
Do not collapse transfers into one physical financial row in B1. A domain service may expose a logical transfer view while preserving paired persistence.

### Transfer fee
Persist as a separately linked expense consistent with Money Manager behavior.

### Opening balance
Opening balance is a first-class transaction semantic compatible with migrated `DO_TYPE=7` rows. It affects account balance but is excluded from income, expense and transfer analytics.

## Deletion/history
Historical financial references must remain interpretable. Categories/accounts referenced by history must not become unresolvable merely because the current UI hides/deletes them. Use explicit lifecycle/tombstone behavior where necessary.

## Database 2: `household_evidence.db`
Owns retained evidence and provenance only. It is **not** a generic Core-style Control Plane and has no pipeline run lifecycle.

It may contain:
- evidence registry;
- content-addressed payloads;
- evidence-to-entity links;
- evidence provenance;
- evidence integrity metadata;
- evidence schema metadata necessary for safe restore/reproduction.

Operational metadata belongs here only when it directly supports evidence integrity. Do not create a miscellaneous operational junk drawer.

## No Household DuckDB
No DuckDB in B1. SQLite is sufficient for Android transactional and operational analytics. Heavy cross-domain analytics remain downstream in Core/Studio.
