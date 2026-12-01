# 05 - Security Architecture

## Scope
Household contains highly sensitive financial history and source evidence. Security is a product requirement, not a final hardening pass.

## Money Manager parity baseline
Official Money Manager behavior includes a 4-digit passcode, optional biometrics, and configurable re-authentication frequency. PFETL must provide at least equivalent usability while using stronger platform primitives.

## Android
Required capabilities:
- application PIN/passcode;
- Android `BiometricPrompt`;
- Android Keystore-backed cryptographic key material;
- configurable lock/re-authentication policy;
- lock on relevant lifecycle transitions;
- secrets never stored plaintext in either SQLite database;
- secure Google credentials/token handling;
- sensitive notification content controls;
- optional sensitive-screen/screenshot protection decision during UX freeze;
- secure temporary-file handling when evidence is previewed/exported.

## Windows
Required capabilities:
- read-only application boundary;
- Windows Hello/user verification for app unlock where feasible;
- OS-backed protection for local secrets/cached sensitive state;
- safe staging of downloaded snapshots;
- safe temporary evidence-file lifecycle;
- no mutation path hidden behind UI-only disabling.

## Database-at-rest decision
The technology spike must explicitly decide whether full SQLite database encryption is required and practical on Android + Windows. This is not assumed solved by app PIN/biometrics. The decision must consider threat model, key recovery, snapshot encryption, performance, licensing and cross-platform driver support.

## Backup encryption
Off-device snapshots containing evidence must be encrypted before or during publication using a design whose key lifecycle and recovery story are explicit. Google Drive account security alone is not treated as the sole encryption boundary.

## Threat cases to test
- stolen unlocked/locked Android device;
- copied database files;
- copied Drive snapshot;
- brute-force PIN attempts;
- biometric unavailable/changed;
- lost key/credential recovery;
- malicious/corrupt snapshot;
- leaked temp evidence file;
- Windows user without authorization opening a cached snapshot.
