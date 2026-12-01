# PFETL Household — Authoritative B0 + Implementation Program

This package is the consolidated authority for building PFETL Household.

- [`b0/README.md`](b0/README.md) — product, parity, architecture, evidence, recovery, security, UX, migration and integration decisions (**WHY / WHAT**).
- [`implementation/README.md`](implementation/README.md) — stack, agent contract, milestones and implementation rules (**HOW / WHEN**).
- `implementation/01-...` through `24-...` — executable phase contracts.

## What to give an AI agent
Do not provide every file by default. For an implementation phase, give the agent:
1. the repository;
2. `implementation/README.md`;
3. the active phase file;
4. only the B0 files linked from that phase.

The active phase contains its own B0 traceability links and stop conditions.

## Supersession
This consolidated package supersedes the earlier separate B0 specification, Architecture Freeze and first implementation-plan drafts wherever they conflict. Preserve the two supplied Money Manager backups privately for Phase 22 migration/reconciliation; they are evidence inputs, not routine agent context.
