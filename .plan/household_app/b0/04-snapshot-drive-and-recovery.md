# 04 - Snapshot, Google Drive and Recovery

## Recovery unit
`household.db` + `household_evidence.db` are one coordinated recovery unit. They must never be advertised as independently restorable states.

## Snapshot creation
Android is the only snapshot producer.

Required flow:
1. establish a consistent application checkpoint;
2. create safe SQLite snapshots/copies using supported SQLite mechanisms;
3. run SQLite integrity checks on both copies;
4. generate hashes;
5. generate a manifest binding the pair;
6. package/encrypt as required by the security architecture;
7. publish only after the artifact is complete and verified.

Never copy live WAL-dependent database files naïvely.

## Snapshot manifest
At minimum:
- snapshot ID and creation time;
- application/snapshot format version;
- both schema versions;
- both database SHA-256 hashes;
- evidence/payload counts or equivalent integrity summary;
- encryption/format metadata that is safe to expose;
- completion marker/version compatibility.

## Google Drive
Drive is the distribution and off-device backup destination, not a live database mount.

Default behavior:
- automatic daily publication from Android;
- manual **Publish/Backup now** action;
- failure leaves local Household fully usable;
- retries are bounded and observable to the user;
- last successful Drive publication is visible.

Money Manager's Android documentation supports Google Drive automatic backup with Daily/Weekly configuration; PFETL retains at least daily automatic off-device backup parity while improving the recovery unit to include retained evidence.

## Current vs history
Recommended logical separation:
- a latest/current snapshot for Windows consumption;
- retained historical snapshots according to a bounded retention policy.

Exact Drive folder naming is an implementation detail after the spike.

## Windows consumption
Windows must never open an incompletely synchronized package. It validates the manifest/hashes, stages the latest valid snapshot locally, and opens both databases read-only.

## Restore
Android restore must:
- authenticate the user;
- validate package/hash/schema/integrity;
- stage both databases;
- validate cross-database evidence links;
- replace both live databases as one operation or recover safely;
- never leave a half-restored pair.
