# PFETL Core 12.3.4 | Final patch fixes

Scope: close the remaining findings from the source audit with minimal changes. Preserve the existing architecture, Gold schema names, financial methodology and unaffected outputs. Paths below are relative to `src/personal_finance_etl/`.

## CORE-01 — Undefined foreign-exposure ratios shown as zero
**Priority: Medium**

**Location:** `domain/wealth/market_valuation.py`, `inject_portfolio_market_values()`.

**Issue:** `Foreign_Exposure_Pct` and `Foreign_Exposure_of_Investments_Pct` use `.otherwise(0.0)` when market net worth or investment market value is nonpositive. Zero exposure and an undefined ratio are different. A wealth exposure ratio can also legitimately exceed 100% when liabilities reduce positive net worth.

**Fix:** Retain the existing numerators and denominators. Return a typed nullable Float64 value for undefined ratios; do not clamp valid ratios. Apply the same semantics to the no-investment branch. Where currency analytics are missing rather than genuinely empty, do not assert known zero exposure; distinguish missing input from a verified domestic-only portfolio using existing source availability. Verify the Gold publication path and Studio consumers preserve nulls. No new table is needed.

**Regression:** Foreign value 45,000 / positive market net worth 30,000 = 1.5; foreign value 0 / positive denominator = 0; zero or negative denominator = null; absent currency analytics with investments present must not imply known zero foreign exposure.

## CORE-02 — Missing tax-if-sold estimates become zero
**Priority: Medium**

**Location:** `application/investments/aggregation_service/service.py`, `InvestmentAggregationService._build_portfolio_table()`; published columns in `infrastructure/warehouse/schema/gold.py` (`gold.investment_by_portfolio`).

**Issue:** Missing LTCG/STCG source columns create literal zeros. The aggregate and final join also fill nulls with zero. This can make unavailable or incomplete estimates appear to be a genuine zero tax liability.

**Fix:** Preserve typed nullable estimates when required source columns or applicable lot estimates are missing. Use the upstream lot-tax contract to distinguish non-applicable components (legitimate zero) from unknown applicable components. Aggregate only complete estimates; do not allow a null-skipping sum to silently publish a partial total. Publish `Total_Tax_If_Sold` only when both component totals are known. Keep the current indicative lot-based methodology; do not introduce portfolio tax optimization or a second tax engine.

**Regression:** Known LTCG 100 + STCG 50 = 150; known zero + known zero = 0; missing required column or unknown applicable lot estimate = unavailable affected component and total. A verified empty portfolio may have zero exposure. Existing complete portfolio totals must remain unchanged.

## CORE-03 — Additional foreign-currency regression coverage
**Priority: Low; test hardening, not a confirmed remaining calculation defect**

**Location:** `domain/wealth/market_valuation.py`, `aggregate_currency_analytics()`; `tests/test_wealth_fire_golden.py`.

**Issue:** The corrected implementation selects the latest observation per month and foreign currency. Protect this behavior with a fixture containing multiple foreign currencies with different closing observation dates, in addition to the existing domestic/foreign regression.

**Fix:** Add a focused test, not a production rewrite. Include domestic rows on the same dates and older observations for each foreign currency. Assert only the latest foreign observations contribute to all five exposure/P&L fields. For a consistent synthetic fixture, USD latest value 45,000 and EUR latest value 20,000 must yield 65,000 foreign exposure regardless of domestic values or earlier foreign rows. Assert the cost-basis and P&L bridge using matching fixture values.

## Closure gate

- Extend the existing wealth, investment and tax golden tests; retain all existing regression coverage.
- Run the repository's `uv run poe fast` and `uv run poe full` gates locally (confirm task definitions in `pyproject.toml`). Run a normal pipeline and inspect the affected Gold columns; validate known-zero and unavailable cases in Studio after its companion patch.
- Preserve existing successful foreign-exposure correction, ISIN metadata and XIRR enrichment. Do not expand Gold merely to eliminate legitimate Silver evidence joins.
- Release a patch only after verification. No other development initiative is required for these findings.

Audit status: source-confirmed findings and proposed fixes; production code has not been modified. Live tests were blocked in the audit environment by unavailable locked dependencies.
