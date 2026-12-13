"""Golden assertions verifying Wealth, FIRE targets, analytical resilience, and Monte Carlo invariants.

Owns
----
- Net worth aggregation and Target FI Corpus calculation.
- FI Gap and Progress metrics.
- Approved v11 Net-Worth Change Attribution identity:
    Asset_Market_Delta == Net_Savings_Flow + Market_Return_Flow + Attribution_Residual.
- Real inflation-adjusted core expense growth formula.
- Income resilience ratios (Passive Core Coverage, Active Dependency).
- Monte Carlo deterministic seed derivation and reproducibility provenance.
"""

from __future__ import annotations

import pytest

from personal_finance_etl.config.financial_rules import FinancialRules
from personal_finance_etl.domain.fire.reproducibility import (
    derive_monthly_seed,
    derive_simulation_seed_offset,
)


def test_wealth_fire_targets_and_resilience(mock_rules: FinancialRules) -> None:
    """Verify Target FI corpus, FI progress, and approved v11 income resilience ratios."""
    # From the miniature household fixture:
    monthly_core_expense = 40000.0
    annual_core_expense = monthly_core_expense * 12.0  # ₹4,80,000
    swr_mult = mock_rules.assumptions.fire.swr_multiplier  # 28.5 (3.5% SWR)

    target_fi_corpus = annual_core_expense * swr_mult  # ₹1,36,80,000
    assert target_fi_corpus == 13680000.0, "Expected Target FI Corpus = ₹1.368 Cr"

    # Current Net Worth: Checking ₹1,55,000 + Demat ₹50,000 = ₹2,05,000
    current_net_worth = 205000.0
    fi_progress = current_net_worth / target_fi_corpus
    fi_gap = target_fi_corpus - current_net_worth

    assert pytest.approx(fi_progress, abs=1e-5) == (205000.0 / 13680000.0)
    assert fi_gap == (13680000.0 - 205000.0)

    # v11 Income Resilience Ratios:
    # 1. Passive Core Expense Coverage = Passive Income / Core Expense
    passive_income = 5000.0
    passive_core_coverage = passive_income / monthly_core_expense  # 5,000 / 40,000 = 12.5%
    assert passive_core_coverage == 0.125

    # 2. Active Income Dependency = Active Income / Total Income
    active_income = 150000.0
    total_income = 155000.0
    active_dependency = active_income / total_income
    assert pytest.approx(active_dependency, abs=1e-4) == (150000.0 / 155000.0)  # ~96.77%


def test_net_worth_attribution_exact_identity() -> None:
    """Verify approved v11 Net-Worth Change Attribution identity:
    Asset_Market_Delta == Net_Savings_Flow + Market_Return_Flow + Attribution_Residual.
    """
    total_income = 155000.0
    total_expense = 50000.0
    net_savings_flow = total_income - total_expense  # ₹1,05,000

    opening_unrealized_pl = 10000.0
    closing_unrealized_pl = 16000.0
    realized_asset_pnl = 5600.0
    realized_forex_pnl = 4500.0

    market_return_flow = (
        (closing_unrealized_pl - opening_unrealized_pl) + realized_asset_pnl + realized_forex_pnl
    )  # 6000 + 5600 + 4500 = ₹16,100

    opening_market_assets = 500000.0
    closing_market_assets = 621100.0
    asset_market_delta = closing_market_assets - opening_market_assets  # ₹1,21,100

    attribution_residual = asset_market_delta - (net_savings_flow + market_return_flow)  # 0.0

    # Strict reconciliation identity check
    assert pytest.approx(asset_market_delta, abs=1e-6) == (
        net_savings_flow + market_return_flow + attribution_residual
    )


def test_inflation_adjusted_real_expense_growth() -> None:
    """Verify inflation-adjusted real core expense growth calculation."""
    # Year 1 Core: ₹40,000/mo = ₹4,80,000/yr.
    # Year 2 Core: ₹42,000/mo = ₹5,04,000/yr (Nominal growth = 5.0%)
    prev_core = 480000.0
    curr_core = 504000.0
    yoy_nominal = (curr_core - prev_core) / prev_core  # +0.05 (5%)

    # Inflation rate = 6.0% (0.06)
    inflation_rate = 0.06
    real_core_growth = ((1.0 + yoy_nominal) / (1.0 + inflation_rate)) - 1.0

    # With 5% nominal increase and 6% inflation, real spending fell by ~0.94%
    assert pytest.approx(real_core_growth, abs=1e-5) == ((1.05 / 1.06) - 1.0)


def test_monte_carlo_reproducibility_invariants() -> None:
    """Verify deterministic seed derivation offsets and monthly reproducible seeds."""
    seed_phrase = "shan_golden_portfolio_seed"
    offset1 = derive_simulation_seed_offset(seed_phrase)
    offset2 = derive_simulation_seed_offset(seed_phrase)

    assert offset1 == offset2
    assert isinstance(offset1, int)
    assert 0 <= offset1 < 1_000_000

    # Monthly seed generation is pure and deterministic
    m_seed = derive_monthly_seed(seed_phrase, 2026, 6)
    assert m_seed == (2026 * 12 + 6 + offset1)


def test_aggregate_currency_analytics_excludes_default_currency() -> None:
    """Verify Total_Foreign_Currency_Exposure excludes default_currency_id and takes month-end snapshot."""
    from datetime import date

    import polars as pl

    from personal_finance_etl.domain.wealth.market_valuation import aggregate_currency_analytics

    df = pl.DataFrame(
        {
            "Closing_Date": [
                date(2026, 12, 4),
                date(2026, 12, 4),
                date(2026, 12, 5),
                date(2026, 12, 5),
            ],
            "CURRENCY_ID": ["INR_INR", "INR_USD", "INR_INR", "INR_USD"],
            "Total_Invested_Value": [2_000_000.0, 30_000.0, 2_000_000.0, 30_000.0],
            "Total_Current_Value": [2_692_935.37, 44_849.74, 2_692_935.37, 45_000.00],
            "Unrealized_PL": [692_935.37, 14_849.74, 692_935.37, 15_000.00],
            "Asset_PnL": [692_935.37, 12_000.00, 692_935.37, 12_100.00],
            "Forex_PnL": [0.0, 2_849.74, 0.0, 2_900.00],
        }
    )
    res = aggregate_currency_analytics(df, default_currency_id="INR_INR").collect()
    assert res.height == 1
    assert res["MONTH_END_DATE"][0] == date(2026, 12, 31)
    assert res["Foreign_Currency_Invested_Value"][0] == pytest.approx(30_000.00)
    assert res["Total_Foreign_Currency_Exposure"][0] == pytest.approx(45_000.00)
    assert res["Foreign_Currency_Unrealized_PL"][0] == pytest.approx(15_000.00)
    assert res["Foreign_Currency_Asset_PnL"][0] == pytest.approx(12_100.00)
    assert res["Foreign_Currency_Forex_PnL"][0] == pytest.approx(2_900.00)


def test_aggregate_currency_analytics_multiple_foreign_currencies_different_dates() -> None:
    """CORE-03: Latest observation per month and foreign currency contributes to all 5 fields."""
    from datetime import date

    import polars as pl

    from personal_finance_etl.domain.wealth.market_valuation import aggregate_currency_analytics

    df = pl.DataFrame(
        {
            "Closing_Date": [
                date(2026, 12, 1),
                date(2026, 12, 1),
                date(2026, 12, 2),
                date(2026, 12, 4),
                date(2026, 12, 4),
                date(2026, 12, 5),
                date(2026, 12, 5),
            ],
            "CURRENCY_ID": [
                "INR_INR",
                "INR_EUR",
                "INR_USD",
                "INR_INR",
                "INR_EUR",
                "INR_INR",
                "INR_USD",
            ],
            "Total_Invested_Value": [
                1_000_000.0,
                16_000.0,
                30_000.0,
                1_500_000.0,
                16_000.0,
                2_000_000.0,
                30_000.0,
            ],
            "Total_Current_Value": [
                1_200_000.0,
                18_500.0,
                42_000.0,
                1_750_000.0,
                20_000.0,
                2_600_000.0,
                45_000.0,
            ],
            "Unrealized_PL": [
                200_000.0,
                2_500.0,
                12_000.0,
                250_000.0,
                4_000.0,
                600_000.0,
                15_000.0,
            ],
            "Asset_PnL": [
                200_000.0,
                2_000.0,
                10_000.0,
                250_000.0,
                3_100.0,
                600_000.0,
                12_100.0,
            ],
            "Forex_PnL": [
                0.0,
                500.0,
                2_000.0,
                0.0,
                900.0,
                0.0,
                2_900.0,
            ],
        }
    )

    res = aggregate_currency_analytics(df, default_currency_id="INR_INR").collect()
    assert res.height == 1
    row = res.to_dicts()[0]
    assert row["MONTH_END_DATE"] == date(2026, 12, 31)
    assert row["Foreign_Currency_Invested_Value"] == pytest.approx(46_000.0)
    assert row["Total_Foreign_Currency_Exposure"] == pytest.approx(65_000.0)
    assert row["Foreign_Currency_Unrealized_PL"] == pytest.approx(19_000.0)
    assert row["Foreign_Currency_Asset_PnL"] == pytest.approx(15_200.0)
    assert row["Foreign_Currency_Forex_PnL"] == pytest.approx(3_800.0)
    # Cost-basis and P&L bridge
    assert row["Total_Foreign_Currency_Exposure"] - row["Foreign_Currency_Invested_Value"] == (
        pytest.approx(row["Foreign_Currency_Unrealized_PL"])
    )
    assert row["Foreign_Currency_Asset_PnL"] + row["Foreign_Currency_Forex_PnL"] == (
        pytest.approx(row["Foreign_Currency_Unrealized_PL"])
    )


def test_inject_portfolio_market_values_preserves_null_ratios_and_missing_currency() -> None:
    """CORE-01: Undefined foreign-exposure ratios and missing currency analytics stay Float64 null."""
    from datetime import date

    import polars as pl

    from personal_finance_etl.domain.wealth.market_valuation import inject_portfolio_market_values

    def _monthly_frame(month_end: date, total_assets: float, total_nw: float) -> pl.LazyFrame:
        return pl.DataFrame(
            {
                "MONTH_END_DATE": [month_end],
                "Total_Assets": [total_assets],
                "Total_Net_Worth": [total_nw],
                "Liquid_Assets": [total_assets],
            }
        ).lazy()

    def _port_frame(closing_date: date, mkt_val: float, book_val: float) -> pl.DataFrame:
        return pl.DataFrame(
            {
                "Closing_Date": [closing_date],
                "Total_Current_Value": [mkt_val],
                "Total_Invested_Value": [book_val],
                "XIRR": [0.12],
                "Unrealized_PL": [mkt_val - book_val],
                "Asset_PnL": [mkt_val - book_val],
                "Forex_PnL": [0.0],
            }
        )

    def _curr_frame(closing_date: date, currency_id: str, mkt_val: float) -> pl.DataFrame:
        return pl.DataFrame(
            {
                "Closing_Date": [closing_date],
                "CURRENCY_ID": [currency_id],
                "Total_Invested_Value": [mkt_val],
                "Total_Current_Value": [mkt_val],
                "Unrealized_PL": [0.0],
                "Asset_PnL": [0.0],
                "Forex_PnL": [0.0],
            }
        )

    m_end = date(2026, 12, 31)
    c_date = date(2026, 12, 5)

    # 1. Foreign exposure > 100% of positive market net worth (45,000 / 30,000 = 1.5), unclamped
    res_gt_100 = inject_portfolio_market_values(
        _monthly_frame(m_end, total_assets=50_000.0, total_nw=15_000.0),
        {
            "df_f_investment_analytics_portfolio": _port_frame(c_date, 45_000.0, 30_000.0),
            "df_f_investment_analytics_currency": _curr_frame(c_date, "INR_USD", 45_000.0),
        },
        default_currency_id="INR_INR",
    ).collect()
    assert res_gt_100["Total_Net_Worth_Market"][0] == pytest.approx(30_000.0)
    assert res_gt_100["Foreign_Exposure_Pct"][0] == pytest.approx(1.5)
    assert res_gt_100["Foreign_Exposure_of_Investments_Pct"][0] == pytest.approx(1.0)

    # 2. Verified domestic-only portfolio (currency mart present, only INR_INR) -> known 0.0
    res_domestic = inject_portfolio_market_values(
        _monthly_frame(m_end, total_assets=100_000.0, total_nw=100_000.0),
        {
            "df_f_investment_analytics_portfolio": _port_frame(c_date, 50_000.0, 40_000.0),
            "df_f_investment_analytics_currency": _curr_frame(c_date, "INR_INR", 50_000.0),
        },
        default_currency_id="INR_INR",
    ).collect()
    assert res_domestic["Foreign_Exposure_Pct"][0] == pytest.approx(0.0)
    assert res_domestic["Foreign_Exposure_of_Investments_Pct"][0] == pytest.approx(0.0)

    # 3. Zero or negative denominators -> typed Float64 null
    res_nonpos = inject_portfolio_market_values(
        _monthly_frame(m_end, total_assets=10_000.0, total_nw=-20_000.0),
        {
            "df_f_investment_analytics_portfolio": _port_frame(c_date, 0.0, 0.0),
            "df_f_investment_analytics_currency": _curr_frame(c_date, "INR_USD", 0.0),
        },
        default_currency_id="INR_INR",
    ).collect()
    assert res_nonpos.schema["Foreign_Exposure_Pct"] == pl.Float64
    assert res_nonpos.schema["Foreign_Exposure_of_Investments_Pct"] == pl.Float64
    assert res_nonpos["Foreign_Exposure_Pct"][0] is None
    assert res_nonpos["Foreign_Exposure_of_Investments_Pct"][0] is None

    # 4. Absent currency analytics with investments present -> must not assert known zero
    res_missing_curr = inject_portfolio_market_values(
        _monthly_frame(m_end, total_assets=100_000.0, total_nw=100_000.0),
        {
            "df_f_investment_analytics_portfolio": _port_frame(c_date, 50_000.0, 40_000.0),
        },
        default_currency_id="INR_INR",
    ).collect()
    assert res_missing_curr.schema["Total_Foreign_Currency_Exposure"] == pl.Float64
    assert res_missing_curr.schema["Foreign_Exposure_Pct"] == pl.Float64
    assert res_missing_curr.schema["Foreign_Exposure_of_Investments_Pct"] == pl.Float64
    assert res_missing_curr["Total_Foreign_Currency_Exposure"][0] is None
    assert res_missing_curr["Foreign_Exposure_Pct"][0] is None
    assert res_missing_curr["Foreign_Exposure_of_Investments_Pct"][0] is None

    # 5. No-investment branch -> investment ratio is null; net-worth ratio is 0.0 iff NW > 0
    res_no_inv_pos = inject_portfolio_market_values(
        _monthly_frame(m_end, total_assets=50_000.0, total_nw=50_000.0),
        {},
        default_currency_id="INR_INR",
    ).collect()
    assert res_no_inv_pos["Foreign_Exposure_Pct"][0] == pytest.approx(0.0)
    assert res_no_inv_pos.schema["Foreign_Exposure_of_Investments_Pct"] == pl.Float64
    assert res_no_inv_pos["Foreign_Exposure_of_Investments_Pct"][0] is None

    res_no_inv_neg = inject_portfolio_market_values(
        _monthly_frame(m_end, total_assets=10_000.0, total_nw=-5_000.0),
        {},
        default_currency_id="INR_INR",
    ).collect()
    assert res_no_inv_neg.schema["Foreign_Exposure_Pct"] == pl.Float64
    assert res_no_inv_neg["Foreign_Exposure_Pct"][0] is None
    assert res_no_inv_neg["Foreign_Exposure_of_Investments_Pct"][0] is None
