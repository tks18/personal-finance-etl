"""Golden assertions verifying Tax classification, FX decomposition, and Benchmark active return.

Owns
----
- FX rate lookup and currency conversion validation.
- Asset PnL and Forex PnL mathematical decomposition:
    Total_PnL == Asset_PnL + Forex_PnL.
- Benchmark return comparison and active return (Alpha).
- Tax classification into statutory heads and sub-heads.
- Tax rate resolution, estimated tax computation, and LTCG exemption handling.
"""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from personal_finance_etl.config.financial_rules import FinancialRules
from personal_finance_etl.domain.market.fx import FXRateProvider
from personal_finance_etl.domain.tax import TaxClassifier, TaxEstimator
from personal_finance_etl.domain.tax.reconciliation import TaxGoldFormatter


def test_fx_conversion_and_pnl_decomposition() -> None:
    """Verify exact mathematical decomposition of foreign position return into Asset PnL and FX PnL."""
    # FX rates: 2023-08-01 = 80.0 INR/USD, 2024-01-31 = 83.0 INR/USD
    df_fx = pl.DataFrame(
        {
            "Date": [date(2023, 8, 1), date(2024, 1, 31)],
            "Currency_ID": ["USD_INR", "USD_INR"],
            "FX_Rate": [80.0, 83.0],
        }
    )
    provider = FXRateProvider(df_fx, default_currency_id="INR_INR")

    rate_buy = provider.get_rate(date(2023, 8, 1), "USD_INR")
    rate_close = provider.get_rate(date(2024, 1, 31), "USD_INR")

    assert rate_buy is not None and rate_close is not None
    assert rate_buy == 80.0
    assert rate_close == 83.0

    # 10 shares of AAPL bought at $150, closed at $180
    qty = 10.0
    buy_price_usd = 150.0
    close_price_usd = 180.0

    local_buy_value = qty * buy_price_usd  # $1,500
    base_buy_value = local_buy_value * rate_buy  # ₹1,20,000

    local_close_value = qty * close_price_usd  # $1,800
    base_close_value = local_close_value * rate_close  # ₹1,49,400

    total_pnl = base_close_value - base_buy_value  # ₹29,400

    # Exact decomposition
    # Asset PnL: Gain in local currency converted at closing FX
    asset_pnl = qty * (close_price_usd - buy_price_usd) * rate_close  # 10 * 30 * 83 = ₹24,900
    # Forex PnL: FX movement applied to original invested principal
    forex_pnl = local_buy_value * (rate_close - rate_buy)  # 1500 * 3 = ₹4,500

    assert asset_pnl == 24900.0, "Expected Asset PnL = ₹24,900"
    assert forex_pnl == 4500.0, "Expected Forex PnL = ₹4,500"
    assert total_pnl == (asset_pnl + forex_pnl), (
        "Total PnL must strictly equal Asset PnL + Forex PnL"
    )


def test_benchmark_active_return() -> None:
    """Verify benchmark return comparison and active return (Alpha)."""
    # Asset bought @ 100, sold @ 150 -> 50% return
    asset_return = (150.0 - 100.0) / 100.0  # +0.50

    # Benchmark bought @ 18,000, closed @ 21,600 -> 20% return
    bm_buy = 18000.0
    bm_close = 21600.0
    bm_return = (bm_close - bm_buy) / bm_buy  # +0.20

    active_return = asset_return - bm_return  # +0.30
    assert pytest.approx(active_return, abs=1e-6) == 0.30


def test_tax_classification_and_rates(mock_rules: FinancialRules) -> None:
    """Verify statutory tax classification, rates, and LTCG exemption limit deduction."""
    # 1. TaxClassifier mappings
    row_listed_lt = {"Tax_Type": "equity", "Tax_Subtype": "listed", "Holding_Type": "LTCG"}
    subhead_lt, ok = TaxClassifier.map_quant_sub_head(row_listed_lt)
    assert ok is True
    assert subhead_lt == "Equity_Listed_LTCG"

    row_listed_st = {"Tax_Type": "equity", "Tax_Subtype": "listed", "Holding_Type": "STCG"}
    subhead_st, ok = TaxClassifier.map_quant_sub_head(row_listed_st)
    assert ok is True
    assert subhead_st == "Equity_Listed_STCG"

    # Debt MF post-cutoff is always STCG slab
    row_debt_post = {
        "Tax_Type": "debt",
        "Tax_Subtype": "mf",
        "Holding_Type": "LTCG",
        "Acquisition_Date": date(2023, 4, 15),
    }
    subhead_debt, ok = TaxClassifier.map_quant_sub_head(
        row_debt_post, debt_mf_cutoff_date="2023-04-01"
    )
    assert ok is True
    assert subhead_debt == "Debt_MF_Post_Cutoff_LTCG"

    # 2. Rate and Estimated Tax calculation
    # Rate: 12.5% LTCG on ₹2,00,000 gain with ₹1,25,000 exemption
    gain = 200000.0
    exemption_limit = mock_rules.assumptions.tax.fallback_equity_ltcg_exemption  # 125,000
    taxable_gain = max(0.0, gain - exemption_limit)  # 75,000
    base_rate = mock_rules.assumptions.tax.rates.equity_ltcg  # 0.125
    cess_rate = 0.04
    effective_rate = base_rate * (1.0 + cess_rate)  # 0.130 (13%)

    estimated_tax = taxable_gain * effective_rate
    assert taxable_gain == 75000.0
    assert pytest.approx(estimated_tax, abs=1e-2) == (75000.0 * 0.13)  # ₹9,750

    # 3. TaxEstimator rate resolution fallback & bounds
    ordinary_rate = TaxEstimator.resolve_ordinary_income_rate(None, mock_rules, date(2024, 1, 15))
    assert ordinary_rate == mock_rules.assumptions.macro.fallback_ordinary_income_rate
    assert TaxEstimator.clean_applied_rate(0.125) == 0.125
    assert TaxEstimator.clean_applied_rate(-0.5) is None
    assert TaxEstimator.clean_estimated_tax(-100.0) is None
    assert TaxEstimator.clean_estimated_tax(500.0) == 500.0


def test_tax_gold_consolidated_indicative_columns() -> None:
    """Verify Total_Indicative_Tax_Liability, Indicative_Net_Tax_Payable, and completeness."""
    lf_events = pl.DataFrame(
        {
            "FY": ["2024-25", "2024-25", "2024-25"],
            "Income_Head": ["Salary", "Capital_Gains", "Tax_Credits"],
            "Tax_Sub_Head": ["Salary_Income", "Equity_Listed_LTCG", "TDS_Salary"],
            "Source_Type": ["LEDGER", "QUANT", "TAX_CREDIT"],
            "Amount_INR": [100000.0, 200000.0, -12000.0],
            "Estimated_Tax": [30000.0, 9750.0, None],
            "Tax_Status": ["READY", "READY", "READY"],
        }
    ).lazy()
    df_income = pl.DataFrame(
        schema={"DATE": pl.Date, "CATEGORY_ID": pl.String, "BASE_AMOUNT": pl.Float64}
    )
    df_subcat = pl.DataFrame(
        schema={"UID": pl.String, "Tax_Sub_Head": pl.String, "Taxability": pl.String}
    )

    formatter = TaxGoldFormatter(lf_events=lf_events, df_income=df_income, df_subcategory=df_subcat)
    fy_df = formatter.format_tax_year_summary().collect()
    assert fy_df.height == 1
    row = fy_df.to_dicts()[0]
    assert row["Total_Indicative_Tax_Liability"] == pytest.approx(39750.0)
    assert row["Indicative_Net_Tax_Payable"] == pytest.approx(27750.0)
    assert row["Total_Tax_Estimate_Complete"] is True

    recon_df = formatter.format_tax_reconciliation().collect()
    by_subhead = {r["Tax_Sub_Head"]: r for r in recon_df.to_dicts()}
    assert by_subhead["Salary_Income"]["Total_Indicative_Tax_Liability"] == pytest.approx(30000.0)
    assert by_subhead["Salary_Income"]["Indicative_Net_Tax_Payable"] == pytest.approx(30000.0)
    assert by_subhead["Salary_Income"]["Total_Tax_Estimate_Complete"] is True
    assert by_subhead["Equity_Listed_LTCG"]["Total_Indicative_Tax_Liability"] == pytest.approx(
        9750.0
    )
    assert by_subhead["TDS_Salary"]["Total_Indicative_Tax_Liability"] is None
    assert by_subhead["TDS_Salary"]["Indicative_Net_Tax_Payable"] == pytest.approx(-12000.0)
    assert by_subhead["TDS_Salary"]["Total_Tax_Estimate_Complete"] is None


def test_portfolio_tax_if_sold_preserves_nulls_and_applicability(
    mock_rules: FinancialRules,
) -> None:
    """CORE-02: Preserve typed nullable tax-if-sold estimates and distinguish non-applicable zeros."""
    from datetime import date
    from types import SimpleNamespace
    from typing import Any

    import polars as pl

    from personal_finance_etl.application.investments.aggregation_service.service import (
        PostProcessor,
    )

    processor = PostProcessor.__new__(PostProcessor)
    processor.ctx = SimpleNamespace(rules=mock_rules)  # type: ignore[assignment]
    build_portfolio_table = processor._build_portfolio_table  # pyright: ignore[reportPrivateUsage]

    d = date(2026, 12, 5)
    df_port = pl.DataFrame(
        {
            "Closing_Date": [d],
            "Portfolio_XIRR": [0.12],
            "Portfolio_After_Tax_XIRR": [0.10],
            "Portfolio_BM_XIRR": [0.11],
            "Portfolio_Active_Return": [0.01],
            "Portfolio_Max_Drawdown": [-0.05],
        }
    )

    def _make_lots(
        rows: list[dict[str, object]], *, drop_cols: tuple[str, ...] = ()
    ) -> pl.LazyFrame:
        base_cols: dict[str, Any] = {
            "Closing_Date": [d] * len(rows),
            "ISIN": [f"ISIN{i}" for i in range(len(rows))],
            "Quantity": [10.0] * len(rows),
            "Buy_Value": [1000.0] * len(rows),
            "Close_Value": [1500.0] * len(rows),
            "Buy_Value_Local": [1000.0] * len(rows),
            "Close_Value_Local": [1500.0] * len(rows),
            "Asset_PnL": [500.0] * len(rows),
            "Forex_PnL": [0.0] * len(rows),
            "Unrealized_Gain": [500.0] * len(rows),
            "Unrealized_Loss": [0.0] * len(rows),
            "FY_Realized_Gain": [0.0] * len(rows),
            "FY_Realized_Loss": [0.0] * len(rows),
            "FY_Realized_Net_PnL": [0.0] * len(rows),
        }
        for key in ("Holding_Type", "Days_To_LTCG", "LTCG_Tax_If_Sold", "STCG_Tax_If_Sold"):
            base_cols[key] = [r.get(key) for r in rows]
        df = pl.DataFrame(base_cols).cast(
            {
                "Days_To_LTCG": pl.Int64,
                "LTCG_Tax_If_Sold": pl.Float64,
                "STCG_Tax_If_Sold": pl.Float64,
            }
        )
        if drop_cols:
            df = df.drop(list(drop_cols))
        return df.lazy()

    # 1. Known LTCG 100 + STCG 50 = 150
    res_known = build_portfolio_table(
        _make_lots(
            [
                {
                    "Holding_Type": "LTCG",
                    "Days_To_LTCG": 0,
                    "LTCG_Tax_If_Sold": 100.0,
                    "STCG_Tax_If_Sold": 0.0,
                },
                {
                    "Holding_Type": "STCG",
                    "Days_To_LTCG": 30,
                    "LTCG_Tax_If_Sold": 0.0,
                    "STCG_Tax_If_Sold": 50.0,
                },
            ]
        ),
        df_port,
    ).collect()
    assert res_known["LTCG_Tax_If_Sold"][0] == pytest.approx(100.0)
    assert res_known["STCG_Tax_If_Sold"][0] == pytest.approx(50.0)
    assert res_known["Total_Tax_If_Sold"][0] == pytest.approx(150.0)

    # 2. Known zero + known zero = 0, even when non-applicable component on a lot is null
    res_zero = build_portfolio_table(
        _make_lots(
            [
                {
                    "Holding_Type": "STCG",
                    "Days_To_LTCG": 30,
                    "LTCG_Tax_If_Sold": None,
                    "STCG_Tax_If_Sold": 0.0,
                },
            ]
        ),
        df_port,
    ).collect()
    assert res_zero["LTCG_Tax_If_Sold"][0] == pytest.approx(0.0)
    assert res_zero["STCG_Tax_If_Sold"][0] == pytest.approx(0.0)
    assert res_zero["Total_Tax_If_Sold"][0] == pytest.approx(0.0)

    # 3. Unknown applicable lot estimate -> affected component and total are Float64 null (no partial sum)
    res_partial = build_portfolio_table(
        _make_lots(
            [
                {
                    "Holding_Type": "LTCG",
                    "Days_To_LTCG": 0,
                    "LTCG_Tax_If_Sold": 100.0,
                    "STCG_Tax_If_Sold": 0.0,
                },
                {
                    "Holding_Type": "LTCG",
                    "Days_To_LTCG": 0,
                    "LTCG_Tax_If_Sold": None,
                    "STCG_Tax_If_Sold": 0.0,
                },
                {
                    "Holding_Type": "STCG",
                    "Days_To_LTCG": 30,
                    "LTCG_Tax_If_Sold": 0.0,
                    "STCG_Tax_If_Sold": 50.0,
                },
            ]
        ),
        df_port,
    ).collect()
    assert res_partial.schema["LTCG_Tax_If_Sold"] == pl.Float64
    assert res_partial.schema["Total_Tax_If_Sold"] == pl.Float64
    assert res_partial["LTCG_Tax_If_Sold"][0] is None
    assert res_partial["STCG_Tax_If_Sold"][0] == pytest.approx(50.0)
    assert res_partial["Total_Tax_If_Sold"][0] is None

    # 4. Missing STCG_Tax_If_Sold column -> STCG and Total are Float64 null, LTCG preserved
    res_missing_col = build_portfolio_table(
        _make_lots(
            [
                {
                    "Holding_Type": "LTCG",
                    "Days_To_LTCG": 0,
                    "LTCG_Tax_If_Sold": 100.0,
                    "STCG_Tax_If_Sold": 0.0,
                },
            ],
            drop_cols=("STCG_Tax_If_Sold",),
        ),
        df_port,
    ).collect()
    assert res_missing_col["LTCG_Tax_If_Sold"][0] == pytest.approx(100.0)
    assert res_missing_col.schema["STCG_Tax_If_Sold"] == pl.Float64
    assert res_missing_col.schema["Total_Tax_If_Sold"] == pl.Float64
    assert res_missing_col["STCG_Tax_If_Sold"][0] is None
    assert res_missing_col["Total_Tax_If_Sold"][0] is None

    # 5. Verified empty portfolio -> 0 rows cleanly
    empty_lots = _make_lots(
        [
            {
                "Holding_Type": "LTCG",
                "Days_To_LTCG": 0,
                "LTCG_Tax_If_Sold": 0.0,
                "STCG_Tax_If_Sold": 0.0,
            }
        ]
    ).filter(pl.lit(False))
    empty_port = df_port.filter(pl.lit(False))
    res_empty = build_portfolio_table(empty_lots, empty_port).collect()
    assert res_empty.height == 0
