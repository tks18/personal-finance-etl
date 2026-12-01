# 07 - Windows Read-Only Companion

## Role
Windows is a rich viewer, not a second Household writer.

## Data acquisition
- consume the latest valid Google Drive-synchronized Household snapshot;
- validate package/manifest/hashes;
- stage locally;
- open both SQLite databases in read-only/query-only mode;
- never migrate or repair the authoritative Android databases.

If a snapshot requires a newer viewer/schema, fail clearly rather than mutate it.

## Functional scope
Windows should support:
- overall dashboard;
- account list/detail;
- transaction history/detail;
- Calendar/Monthly/Yearly analytical views where useful;
- income analytics;
- expense analytics;
- budget/statistical views;
- search/filter;
- evidence metadata/preview/reproduction;
- snapshot timestamp/health/provenance.

## Structural read-only enforcement
Read-only is enforced in the data layer, not only by hiding buttons. There are no write repositories/services in the Windows composition root.

## Evidence reproduction
Evidence BLOBs are streamed/exported to controlled temporary or user-selected files, then verified against the stored SHA-256. Temporary files are cleaned according to security policy.

## UX
Use the larger desktop surface deliberately: side navigation, multi-column account detail, tables, keyboard/mouse affordances and richer simultaneous analytical context are encouraged, while preserving the same financial semantics as Android.
