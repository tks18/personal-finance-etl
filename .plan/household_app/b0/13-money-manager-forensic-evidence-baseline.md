# 13 — Money Manager Forensic Evidence Baseline

## Status
Normative evidence appendix for B0. This file records only Money Manager facts that were established from the two supplied production `.mmbak` SQLite snapshots or explicitly confirmed by Shan. It exists so implementation agents do not need the original private backups unless Phase 22 migration work requires them locally.

## Source snapshots
- `MMGF(08-02-25-230820).mmbak`
- `MMGF(08-03-25-103856).mmbak`

Both were identified as SQLite databases using Money Manager schema `user_version = 19`. The second snapshot is a later longitudinal snapshot of the same usage universe.

## Confirmed structural facts
- Money Manager persists transactional state in SQLite.
- Stable textual UIDs are pervasive across financial entities.
- Major observed tables include `INOUTCOME`, `ASSETS`, `ASSETGROUP`, `ZCATEGORY`, `CURRENCY`, `BUDGET`, `BUDGET_AMOUNT`, `REPEATTRANSACTION`, `FAVTRANSACTION`, `PHOTO`, `TAG`, `TX_TAG`, `MEMO`, `MESSAGEMACRO2`, `SMS_RAW_READ`, `CODE_DATA`, `CODE_LINK`, and `ZETC`.
- Relationships are largely application-managed rather than declared through SQLite foreign keys. PFETL may strengthen integrity without changing parity behavior.
- `PHOTO` stores external-file metadata/path references rather than canonical photo bytes. PFETL deliberately replaces this with retained BLOB evidence.

## Longitudinal facts
Between the two supplied snapshots:
- transactions increased from 1,183 to 1,355 (+172);
- accounts/assets increased from 72 to 75 (+3);
- categories increased from 209 to 212 (+3);
- the original 1,183 transaction UIDs remained present and unchanged;
- no new recurrence/bookmark/SMS/memo population appeared, so those storage enums are not treated as reverse-engineered authority.

## Financial semantics locked from evidence
### Opening balance
Shan explicitly confirmed Money Manager `DO_TYPE = 7` represents opening balances entered when recording began. Opening balances affect account balance but are not income, expense, or transfer activity.

### Transfers
The snapshots show exact paired populations for `DO_TYPE = 3` and `DO_TYPE = 4`, with transfer-link fields populated correspondingly. B1 preserves the paired persisted transfer mechanism rather than redesigning it into a single physical transfer row.

### Transfer fees
Observed `txUidFee` relationships plus Money Manager documented behavior support a separately linked expense for transfer fees. B1 preserves this behavior.

### Historical references
Some historical transaction category UIDs do not resolve to currently visible category rows, while account references remain resolvable. Implementation must preserve historical interpretability and must not hard-delete referenced financial classification history merely to simplify current UI state.

## Deliberately unresolved Money Manager internals
The supplied production backups do not establish authoritative persistence enums for recurrence, bookmarks, memo internals, SMS macro parsing, or tag-link lifecycle. Because Shan does not rely on the legacy implementations, B1 implements useful equivalent-or-better behavior under the parity classifications rather than fabricating undocumented Realbyte internals.

## Privacy rule
Do not copy private transaction values, account names, balances, payees, or other personal financial content from the source backups into source code, fixtures, documentation, screenshots, logs, or test data. Migration/reconciliation tooling must report aggregate/exact reconciliation results without leaking unnecessary source values.
