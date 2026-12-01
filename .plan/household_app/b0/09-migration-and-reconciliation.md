# 09 - Money Manager Migration and Reconciliation

## Source authority
The supplied production `.mmbak` snapshots are the authoritative migration fixtures for the historical data actually used by Shan. No additional production backups are required.

## Known mapping direction
- `ASSETS` -> Household account/card records;
- `ASSETGROUP` -> account groups;
- `ZCATEGORY` -> hierarchical categories/lifecycle;
- `CURRENCY` -> currencies;
- `INOUTCOME` income/expense types -> compatible transaction records;
- `INOUTCOME` paired transfer types 3/4 + `txUidTrans` -> paired Household transfer records;
- `txUidFee` -> linked fee expense;
- `DO_TYPE=7` -> opening balance semantic;
- `BUDGET`/`BUDGET_AMOUNT` -> budget/default/period override behavior;
- `TAG`/`TX_TAG` -> tags where present;
- `PHOTO` -> evidence metadata only when original referenced bytes can be supplied; the `.mmbak` alone does not contain those bytes.

Unused legacy message/recurrence tables are not blindly cloned.

## Reconciliation gates
Migration success requires more than row counts:
- transaction counts by type and period;
- opening balances;
- account balances;
- income totals;
- expense totals;
- paired transfer counts/amounts;
- transfer-fee totals;
- card balances/settlement behavior;
- category/subcategory totals;
- currency totals/facts;
- budget configuration;
- historical/deleted category references;
- evidence metadata imported where available.

## Historical identity
Unresolved historical category references observed in the Money Manager snapshots must be handled deliberately. Migration must not silently remap/drop history to force referential cleanliness.

## Parity gate
B1 financial-model redesign is forbidden until the migrated production history reconciles and required Money Manager behavior/UX acceptance passes.
