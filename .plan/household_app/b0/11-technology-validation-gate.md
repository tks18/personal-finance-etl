# 11 - Technology Validation Gate

## Preferred candidate
Kotlin Multiplatform + Compose Multiplatform remains the preferred candidate for Android + Windows, subject to an executable spike. Flutter is fallback, not co-equal paper analysis indefinitely.

## Spike must implement the real architecture
### Android writer
- create account;
- create opening balance;
- create expense;
- create paired transfer;
- attach a PDF/image as evidence;
- persist to `household.db` + `household_evidence.db`;
- reproduce evidence and verify SHA-256;
- exercise PIN/biometric/Keystore approach;
- run a retry-safe background task;
- create a coordinated snapshot package.

### Snapshot
- safe SQLite copies/checkpoints;
- integrity checks;
- manifest and hashes;
- package/encryption proof;
- simulated/real Google Drive publication depending credentials/environment.

### Windows reader
- validate/stage snapshot;
- open both DBs structurally read-only;
- render account/transaction view;
- render one analytical view;
- reproduce attached evidence and verify hash;
- exercise Windows user-verification/secret-protection approach where environment permits.

## Technology decisions the spike must close
- SQLDelight or alternative SQLite access/migrations;
- exact two-database transaction boundaries;
- snapshot mechanism;
- BLOB streaming behavior and practical size limits;
- full-database encryption decision;
- Android WorkManager/background behavior;
- Android biometric/Keystore integration;
- Windows Hello/OS secret protection integration;
- Google Drive publication API strategy;
- shared/adaptive Compose UI viability;
- Android and Windows packaging.

## Failure rule
If a platform/security/database requirement needs fragile hacks, revisit the stack before implementation planning. Do not paper over failed spike gates with TODOs in the phase plan.
