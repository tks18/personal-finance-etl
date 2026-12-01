# 08 - UX and Analytics Parity

## Principle
Parity includes **data**, **behavior**, and **experience**. A correct database wrapped in a generic CRUD UI does not pass.

## Official Money Manager baseline
Current Realbyte documentation establishes:
- Home/Trans review modes: Calendar, Weekly, Monthly and Summary/Total;
- daily drill-through and memo entry;
- bookmarks/templates;
- search and compound filtering;
- income/expense/transfer entry;
- Stats category ratios and drill-down;
- Stats period modes including Weekly, Annually, Period, List and Trend;
- account list totals and account transaction history;
- Android 4.11.x added Daily, Monthly and Annually views on detailed Account pages.

PFETL must reproduce the useful experience and may improve visualization/drill-down without changing financial mechanics.

## Android information architecture
### Home / Transactions
- Calendar;
- Weekly;
- Monthly;
- Summary;
- search/filter;
- fast add;
- templates/bookmarks;
- daily memo if retained;
- transaction detail/evidence.

### Accounts
Account list shows assets/liabilities and respects hide/include-in-total semantics.

### Account detail
First-class workspace, not a plain transaction list:
- balance/current state;
- transaction history;
- Daily view;
- Monthly view;
- Annual view;
- Income analytics;
- Expense analytics;
- Yearly analytics/trends;
- evidence drill-through;
- account/card settings where editable on Android.

### Stats
At minimum preserve:
- income and expense views;
- category/subcategory ratios;
- category drill-down;
- period navigation;
- Weekly/Annual/custom Period/List/Trend modes where useful;
- budget context.

### Budgets / cards / search
Dedicated surfaces should reproduce Money Manager behavior before PFETL embellishment.

## PFETL improvements after parity
Examples that do not alter accounting:
- stronger visual hierarchy;
- faster drill-down from chart -> category -> transaction -> evidence;
- better period comparisons;
- account-specific trends;
- evidence availability indicators;
- richer desktop layout;
- saved read-only analytical filters if useful.

## Household vs Analytics Studio
Household analytics answer immediate operational questions from Household transactional truth. Analytics Studio remains the cross-domain analytical environment combining household, investments, wealth, FIRE, tax and operational evidence. Household does not recreate Studio's entire analytical warehouse.

## UX acceptance
Every parity surface must have an explicit navigation, state, empty/error/loading, period and drill-down contract before implementation planning. Screenshots/visual study of the installed Money Manager app may be used later as behavioral reference, but PFETL must not copy protected branding/assets or proprietary source implementation.
