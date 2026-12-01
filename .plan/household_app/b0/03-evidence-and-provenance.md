# 03 - Evidence and Provenance

## Goal
An attached source must remain reproducible even after the original Android file is deleted or unavailable.

## Canonical flow
```text
user selects receipt.pdf
  -> read bytes
  -> SHA-256
  -> retain payload BLOB
  -> create evidence registry record
  -> create link to transaction/entity
  -> verify persisted hash
```

## Logical model
### Evidence registry
Universal metadata such as:
- evidence_id;
- original filename;
- extension/MIME;
- byte size;
- SHA-256;
- retained timestamp;
- source/import provenance.

### Payload
Content identity is the byte hash. Store raw bytes as SQLite BLOB. Identical bytes should be physically retained once when practical.

### Evidence link
Generic relation:
- evidence_id;
- entity kind;
- entity ID;
- relationship kind.

Initial entity kind is transaction, but the relation must permit later account/card/loan/etc. evidence without schema redesign.

## Lifecycle
- attaching creates/links evidence after payload verification;
- unlinking does not automatically destroy shared payload bytes;
- deleting a transaction must follow an explicit evidence-retention policy, not cascade-delete source evidence accidentally;
- orphan payload cleanup, if ever supported, must be deliberate and integrity-checked;
- replacing an attachment creates a new content identity rather than silently mutating historical bytes.

## Acceptance invariant
1. attach a file;
2. record its original SHA-256;
3. delete the original source file;
4. snapshot and restore on another machine;
5. reproduce the evidence;
6. reproduced SHA-256 must equal the original.

This is a hard release gate.

## Future knowledge layer
OCR/extraction/embeddings remain derived, rebuildable products keyed back to canonical evidence/payload IDs. They never replace retained bytes as truth.
