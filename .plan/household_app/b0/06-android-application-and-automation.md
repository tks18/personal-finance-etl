# 06 - Android Application and Automation

## Android role
Android is the complete product and sole authoritative writer.

## Major functional areas
- Home/Transactions;
- Calendar / Weekly / Monthly / Summary;
- Accounts and account detail;
- Income/expense/yearly analytics;
- credit cards;
- budgets;
- categories/tags;
- search/filter;
- templates/bookmarks;
- automation;
- evidence;
- backup/restore/Drive publication;
- security/settings;
- Money Manager import/reconciliation.

## Automation
Do not reproduce Realbyte's empty/unused recurrence table merely for schema parity. Build an enterprise-grade rule engine preserving useful behavior.

Conceptual model:
```text
AutomationRule
  -> schedule
  -> transaction template
  -> materialization policy
  -> occurrence identity/history
  -> resulting Money-Manager-compatible financial records
```

Support recurring income, expense and transfer. Materialized transfers still use paired transfer persistence.

Required semantics before implementation:
- start/end;
- frequency/interval;
- next occurrence;
- missed execution after device downtime;
- editing future schedule without rewriting historical transactions;
- skip/disable;
- automatic post vs pending/confirmation policy;
- deterministic occurrence identity to prevent duplicate execution after WorkManager retries.

## Background execution
Android persistent work should use platform-supported scheduling (expected: WorkManager, subject to spike). Backup publication, automation and maintenance must tolerate process death/retry.

## SMS future seam
Legacy `MESSAGEMACRO2`/`SMS_RAW_READ` parity is not required. A later Android feature may capture/import bank SMS as immutable evidence, parse it deterministically, and propose/link candidate transactions. Original SMS remains evidence; parsed meaning is derived.
