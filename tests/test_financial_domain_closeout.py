# pyright: reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false
"""Production-path regression tests for financial domain calculations and semantics.

Covers
------
- Taxpayer-wide shared annual eligible domestic equity LTCG exemption allocation,
  prior realisations, exhausted allowance, non-eligible buckets, mixed STCG/LTCG,
  signed realised loss offsets, FY boundaries, explicit zero exemption, and missing rates.
- Rebuilding after-tax terminals and liquidation-adjusted XIRR across portfolio/groups.
- Removal of misleading realised-as-unrealised FY tax summary alias columns.
- Running maximum drawdown calculation over recovery and monotonic series.
- Liquidation-adjusted XIRR propagation when tax values are zero or unavailable.
- FIRE conditional survival probability when zero paths reach FI within horizon.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np
import polars as pl
import pytest

from personal_finance_etl.application.tax.tax_service import TaxService
from personal_finance_etl.config.financial_rules import FinancialRules
from personal_finance_etl.domain.fire.simulation.kernel import _run_mc_simulations_numba
from personal_finance_etl.domain.investments.contracts import CashflowDict, RealizedEventDict
from personal_finance_etl.domain.investments.performance.attribution import (
    RealizedGainsCalculator,
)
from personal_finance_etl.domain.investments.performance.xirr import (
    PortfolioXIRRCalculator,
    calculate_xirr,
)
from personal_finance_etl.domain.investments.portfolio.analytics import (
    AdvancedAnalyticsCalculator,
    HarvestRecommendationCalculator,
)
from personal_finance_etl.domain.investments.portfolio.liquidation_tax import (
    AnnualAllowanceState,
    allocate_portfolio_liquidation_tax,
    build_annual_allowance_state,
    compute_fy_eligible_realized_tax,
    is_eligible_equity_ltcg,
    rebuild_after_tax_terminals,
)
from personal_finance_etl.domain.market.macro import FYMacroParametersTable
from personal_finance_etl.domain.tax.classification import (
    TaxAllowanceEligibility,
    TaxClassifier,
    classify_equity_ltcg_allowance_eligibility,
)
from personal_finance_etl.domain.tax.events.schema import TAX_EVENT_SCHEMA
from personal_finance_etl.domain.tax.reconciliation.reconciler import TaxGoldFormatter
from personal_finance_etl.domain.tax.reconciliation.schemas import TAX_YEAR_SUMMARY_SCHEMA
from personal_finance_etl.infrastructure.warehouse.schema.gold import GOLD_DDL


def _make_fy_table(
    rules: FinancialRules,
    *,
    exemption: float = 125_000.0,
    equity_ltcg_rate: float = 0.10,
) -> FYMacroParametersTable:
    df = pl.DataFrame(
        {
            "FY": ["2024-25", "2025-26"],
            "FY_Start_Date": ["2024-04-01", "2025-04-01"],
            "FY_End_Date": ["2025-03-31", "2026-03-31"],
            "Debt_MF_Cutoff_Date": ["2023-04-01", "2023-04-01"],
            "Equity_Listed_LTCG": [equity_ltcg_rate, equity_ltcg_rate],
            "Equity_Listed_STCG": [0.15, 0.15],
            "Equity_Unlisted_LTCG": [0.10, 0.10],
            "Equity_Unlisted_STCG": [0.30, 0.30],
            "Debt_MF_Pre_Cutoff_LTCG": [0.10, 0.10],
            "Debt_MF_Pre_Cutoff_STCG": [0.30, 0.30],
            "Debt_MF_Post_Cutoff_LTCG": [0.30, 0.30],
            "Debt_MF_Post_Cutoff_STCG": [0.30, 0.30],
            "Other_Debt_LTCG": [0.10, 0.10],
            "Other_Debt_STCG": [0.30, 0.30],
            "REIT_LTCG": [0.10, 0.10],
            "REIT_STCG": [0.15, 0.15],
            "Gold_LTCG": [0.10, 0.10],
            "Gold_STCG": [0.30, 0.30],
            "SGB_LTCG": [0.0, 0.0],
            "SGB_STCG": [0.30, 0.30],
            "Default_LTCG": [0.10, 0.10],
            "Default_STCG": [0.30, 0.30],
            "Equity_LTCG_Exemption": [exemption, exemption],
            "Risk_Free_Rate": [0.07, 0.07],
            "Inflation_Rate": [0.05, 0.05],
            "Estimated_Ordinary_Income_Tax_Rate": [0.30, 0.30],
        }
    )
    return FYMacroParametersTable(df, rules=rules)


def _lot_row(
    *,
    closing_date: date,
    isin: str,
    lot_id: str,
    holding_type: str = "LTCG",
    tax_type: str = "equity",
    tax_subtype: str = "listed",
    tax_rate: float | None = 0.10,
    unreal_ltcg: float = 0.0,
    unreal_stcg: float = 0.0,
    pnl: float | None = None,
    close_value: float = 200_000.0,
) -> dict[str, Any]:
    effective_pnl = pnl if pnl is not None else (unreal_ltcg + unreal_stcg)
    return {
        "Closing_Date": closing_date,
        "ISIN": isin,
        "Lot_ID": lot_id,
        "Holding_Type": holding_type,
        "TAX_TYPE": tax_type,
        "TAX_SUBTYPE": tax_subtype,
        "Tax_Rate": tax_rate,
        "Unrealized_LTCG": unreal_ltcg,
        "Unrealized_STCG": unreal_stcg,
        "P/L": effective_pnl,
        "Close_Value": close_value,
        "LTCG_Tax_If_Sold": 0.0,
        "STCG_Tax_If_Sold": 0.0,
        "After_Tax_PL": effective_pnl,
        "After_Tax_Close_Value": close_value,
    }


def _realized_event(
    *,
    disposal_date: date,
    gain_loss: float,
    holding_type: str = "LTCG",
    tax_type: str = "equity",
    tax_subtype: str = "listed",
    applied_rate: float = 0.10,
) -> RealizedEventDict:
    return {
        "Realized_Event_ID": f"RE_{disposal_date.isoformat()}_{gain_loss}",
        "Disposal_Date": disposal_date,
        "Realized_Gain_Loss": gain_loss,
        "Holding_Type": holding_type,
        "Tax_Type": tax_type,
        "Tax_Subtype": tax_subtype,
        "Applied_Rate": applied_rate,
        "Estimated_Tax": max(0.0, gain_loss) * applied_rate,
    }


# ---------------------------------------------------------------------------
# Shared annual eligible equity LTCG allowance and liquidation tax allocation
# ---------------------------------------------------------------------------


def test_shared_allowance_allocated_proportionally_across_two_lots(
    mock_rules: FinancialRules,
) -> None:
    """Two eligible lots each +100k, E=125k, r=10% => total tax 7,500 (3,750 each)."""
    fy_table = _make_fy_table(mock_rules, exemption=125_000.0, equity_ltcg_rate=0.10)
    d = date(2025, 6, 15)
    df = pl.DataFrame(
        [
            _lot_row(closing_date=d, isin="INE001", lot_id="L1", unreal_ltcg=100_000.0),
            _lot_row(closing_date=d, isin="INE002", lot_id="L2", unreal_ltcg=100_000.0),
        ]
    )
    out = allocate_portfolio_liquidation_tax(df, fy_table, realized_events=[])
    taxes = out["LTCG_Tax_If_Sold"].to_list()
    assert taxes == pytest.approx([3_750.0, 3_750.0])
    assert sum(taxes) == pytest.approx(7_500.0)
    assert out["After_Tax_PL"].to_list() == pytest.approx([96_250.0, 96_250.0])
    assert out["After_Tax_Close_Value"].to_list() == pytest.approx([196_250.0, 196_250.0])
    # Pre-tax P/L and Close_Value must remain untouched.
    assert out["P/L"].to_list() == [100_000.0, 100_000.0]
    assert out["Close_Value"].to_list() == [200_000.0, 200_000.0]


def test_prior_realisation_exhaustion_and_signed_loss_offsets(
    mock_rules: FinancialRules,
) -> None:
    """Verify prior realisation, exhausted allowance, and signed same-regime loss offset."""
    fy_table = _make_fy_table(mock_rules, exemption=125_000.0, equity_ltcg_rate=0.10)
    d = date(2025, 7, 1)
    df = pl.DataFrame([_lot_row(closing_date=d, isin="INE001", lot_id="L1", unreal_ltcg=100_000.0)])

    # Prior realised 100k => remaining allowance 25k => incremental tax 7,500
    ev_partial = [_realized_event(disposal_date=date(2025, 5, 1), gain_loss=100_000.0)]
    out_partial = allocate_portfolio_liquidation_tax(df, fy_table, ev_partial)
    assert out_partial["LTCG_Tax_If_Sold"][0] == pytest.approx(7_500.0)
    assert compute_fy_eligible_realized_tax(ev_partial, fy_table)["2025-26"] == pytest.approx(
        (10_000.0, 0.0)
    )

    # Exhausted allowance: R=150k => realised tax 2,500, incremental tax 10,000
    ev_exhausted = [_realized_event(disposal_date=date(2025, 5, 1), gain_loss=150_000.0)]
    out_exhausted = allocate_portfolio_liquidation_tax(df, fy_table, ev_exhausted)
    assert out_exhausted["LTCG_Tax_If_Sold"][0] == pytest.approx(10_000.0)
    assert compute_fy_eligible_realized_tax(ev_exhausted, fy_table)["2025-26"] == pytest.approx(
        (15_000.0, 2_500.0)
    )

    # Signed loss: +100k and -40k => R=60k => remaining 65k => incremental tax 3,500
    ev_signed = [
        _realized_event(disposal_date=date(2025, 5, 1), gain_loss=100_000.0),
        _realized_event(disposal_date=date(2025, 6, 1), gain_loss=-40_000.0),
    ]
    out_signed = allocate_portfolio_liquidation_tax(df, fy_table, ev_signed)
    assert out_signed["LTCG_Tax_If_Sold"][0] == pytest.approx(3_500.0)


def test_non_eligible_mixed_stcg_fy_boundary_and_zero_exemption(
    mock_rules: FinancialRules,
) -> None:
    """Non-eligible buckets never receive allowance; FY boundary isolates March 31 vs April 1."""
    fy_table = _make_fy_table(mock_rules, exemption=125_000.0, equity_ltcg_rate=0.10)
    d = date(2025, 6, 15)

    # Foreign, unlisted, debt, and gold LTCG each +100k at 10% => 10,000 each (no allowance)
    df_ineligible = pl.DataFrame(
        [
            _lot_row(
                closing_date=d,
                isin="US1",
                lot_id="L1",
                tax_type="equity",
                tax_subtype="foreign",
                unreal_ltcg=100_000.0,
            ),
            _lot_row(
                closing_date=d,
                isin="UN1",
                lot_id="L2",
                tax_type="equity",
                tax_subtype="unlisted",
                unreal_ltcg=100_000.0,
            ),
            _lot_row(
                closing_date=d,
                isin="DT1",
                lot_id="L3",
                tax_type="debt",
                tax_subtype="mf_pre",
                unreal_ltcg=100_000.0,
            ),
            _lot_row(
                closing_date=d,
                isin="GD1",
                lot_id="L4",
                tax_type="gold",
                tax_subtype="",
                unreal_ltcg=100_000.0,
            ),
            _lot_row(
                closing_date=d,
                isin="EQ1",
                lot_id="L5",
                holding_type="STCG",
                tax_type="equity",
                tax_subtype="listed",
                tax_rate=0.15,
                unreal_stcg=50_000.0,
            ),
        ]
    )
    out = allocate_portfolio_liquidation_tax(df_ineligible, fy_table, realized_events=[])
    assert out.filter(pl.col("ISIN") == "US1")["LTCG_Tax_If_Sold"][0] == pytest.approx(10_000.0)
    assert out.filter(pl.col("ISIN") == "UN1")["LTCG_Tax_If_Sold"][0] == pytest.approx(10_000.0)
    assert out.filter(pl.col("ISIN") == "DT1")["LTCG_Tax_If_Sold"][0] == pytest.approx(10_000.0)
    assert out.filter(pl.col("ISIN") == "GD1")["LTCG_Tax_If_Sold"][0] == pytest.approx(10_000.0)
    assert out.filter(pl.col("ISIN") == "EQ1")["STCG_Tax_If_Sold"][0] == pytest.approx(7_500.0)

    # Prior FY March 31 realisation must NOT consume new FY allowance on April 1.
    ev_prev_fy = [_realized_event(disposal_date=date(2025, 3, 31), gain_loss=200_000.0)]
    df_new_fy = pl.DataFrame(
        [_lot_row(closing_date=date(2025, 4, 1), isin="EQ2", lot_id="L1", unreal_ltcg=100_000.0)]
    )
    out_new_fy = allocate_portfolio_liquidation_tax(df_new_fy, fy_table, ev_prev_fy)
    assert out_new_fy["LTCG_Tax_If_Sold"][0] == pytest.approx(0.0)

    # Future disposal must NOT leak backwards into earlier valuation date.
    ev_future = [_realized_event(disposal_date=date(2025, 8, 1), gain_loss=200_000.0)]
    out_before_future = allocate_portfolio_liquidation_tax(df_new_fy, fy_table, ev_future)
    assert out_before_future["LTCG_Tax_If_Sold"][0] == pytest.approx(0.0)

    # Known zero exemption explicitly configured must be respected.
    fy_zero = _make_fy_table(mock_rules, exemption=0.0, equity_ltcg_rate=0.10)
    out_zero = allocate_portfolio_liquidation_tax(df_new_fy, fy_zero, realized_events=[])
    assert out_zero["LTCG_Tax_If_Sold"][0] == pytest.approx(10_000.0)

    # Missing rate leaves tax and after-tax value as None (never silently zero).
    df_missing_rate = pl.DataFrame(
        [
            _lot_row(
                closing_date=d,
                isin="EQ3",
                lot_id="L1",
                tax_rate=None,
                unreal_ltcg=100_000.0,
            )
        ]
    )
    out_missing = allocate_portfolio_liquidation_tax(df_missing_rate, fy_table, realized_events=[])
    assert out_missing["LTCG_Tax_If_Sold"][0] is None
    assert out_missing["After_Tax_Close_Value"][0] is None
    terminals = rebuild_after_tax_terminals(out_missing, None)
    assert terminals["__portfolio__"][d] is None


def test_eligibility_and_harvest_stepup_strict_listed_equity(mock_rules: FinancialRules) -> None:
    """Only domestic listed equity LTCG qualifies for eligibility and step-up candidates."""
    assert is_eligible_equity_ltcg("equity", "listed", "LTCG") is True
    assert is_eligible_equity_ltcg("equity", "unlisted", "LTCG") is False
    assert is_eligible_equity_ltcg("equity", "foreign", "LTCG") is False
    assert is_eligible_equity_ltcg("equity", "listed", "STCG") is False
    assert is_eligible_equity_ltcg("debt", "listed", "LTCG") is False

    lf = pl.LazyFrame(
        {
            "Holding_Type": ["LTCG", "LTCG"],
            "TAX_TYPE": ["equity", "equity"],
            "TAX_SUBTYPE": ["listed", "unlisted"],
            "Unrealized_LTCG": [50_000.0, 50_000.0],
            "Equity_LTCG_Exemption": [125_000.0, 125_000.0],
            "Unrealized_Loss": [0.0, 0.0],
            "Days_To_LTCG": [0, 0],
            "P/L": [50_000.0, 50_000.0],
        }
    )
    res = HarvestRecommendationCalculator.calculate(lf, mock_rules).collect()
    assert res["Stepup_Eligible"].to_list() == [True, False]


# ---------------------------------------------------------------------------
# Separation of realised tax summary from unrealised exposure
# ---------------------------------------------------------------------------


def test_tax_year_summary_drops_misleading_exposure_aliases() -> None:
    """Removed alias columns are absent from schema, formatted output, and Gold DDL."""
    removed = (
        "Indicative_Unrealized_Tax_Liability",
        "Indicative_Harvestable_Tax_Savings",
        "Indicative_Net_Tax_Exposure",
    )
    for col in removed:
        assert col not in TAX_YEAR_SUMMARY_SCHEMA
        assert col not in GOLD_DDL

    df_events = pl.DataFrame(
        [
            {
                "Tax_Event_ID": "E1",
                "FY": "2025-26",
                "Event_Date": date(2025, 6, 1),
                "Source_Type": "LEDGER",
                "Source_ID": "S1",
                "Income_Head": "Salary",
                "Tax_Sub_Head": "Salary",
                "Amount_INR": 100_000.0,
                "Applied_Rate": 0.30,
                "Estimated_Tax": 30_000.0,
                "CURRENCY_ID": "INR_INR",
                "Tax_Status": "READY",
                "Tax_Status_Reason": None,
                "ISIN": None,
                "Lot_ID": None,
            },
            {
                "Tax_Event_ID": "E2",
                "FY": "2025-26",
                "Event_Date": date(2025, 7, 1),
                "Source_Type": "QUANT",
                "Source_ID": "Q1",
                "Income_Head": "Capital Gains",
                "Tax_Sub_Head": "Equity LTCG",
                "Amount_INR": 100_000.0,
                "Applied_Rate": 0.10,
                "Estimated_Tax": 9_750.0,
                "CURRENCY_ID": "INR_INR",
                "Tax_Status": "READY",
                "Tax_Status_Reason": None,
                "ISIN": "INE001",
                "Lot_ID": "L1",
            },
            {
                "Tax_Event_ID": "E3",
                "FY": "2025-26",
                "Event_Date": date(2025, 8, 1),
                "Source_Type": "TAX_CREDIT",
                "Source_ID": "TC1",
                "Income_Head": "TAX_CREDIT",
                "Tax_Sub_Head": "TDS",
                "Amount_INR": -12_000.0,
                "Applied_Rate": None,
                "Estimated_Tax": None,
                "CURRENCY_ID": "INR_INR",
                "Tax_Status": "READY",
                "Tax_Status_Reason": None,
                "ISIN": None,
                "Lot_ID": None,
            },
        ],
        schema=TAX_EVENT_SCHEMA,
    )
    formatter = TaxGoldFormatter(df_events.lazy(), pl.DataFrame(), pl.DataFrame())
    summary = formatter.format_tax_year_summary().collect()
    for col in removed:
        assert col not in summary.columns
    assert summary["Total_Indicative_Tax_Liability"][0] == pytest.approx(39_750.0)
    assert summary["Indicative_Net_Tax_Payable"][0] == pytest.approx(27_750.0)


# ---------------------------------------------------------------------------
# Running maximum drawdown
# ---------------------------------------------------------------------------


def test_max_drawdown_tracks_historical_minimum_through_recovery(
    mock_rules: FinancialRules,
) -> None:
    """MDD must retain peak-to-trough loss magnitude even after full recovery."""
    fy_table = _make_fy_table(mock_rules)
    calc = AdvancedAnalyticsCalculator(fy_table, mock_rules)

    def _run_series(values: list[float]) -> list[float]:
        dates = [date(2025, 1, i + 1) for i in range(len(values))]
        df_port = pl.DataFrame({"Closing_Date": dates})
        terminals = {d: {"val": v, "shadow_val": v} for d, v in zip(dates, values, strict=True)}
        out = calc.calculate(df_port, dates, terminals, cashflows=[])
        return out["Portfolio_Max_Drawdown"].to_list()

    assert _run_series([100.0, 50.0, 100.0]) == pytest.approx([0.0, -0.5, -0.5])
    assert _run_series([100.0, 80.0, 90.0, 60.0, 120.0]) == pytest.approx(
        [0.0, -0.2, -0.2, -0.4, -0.4]
    )
    assert _run_series([100.0, 110.0, 125.0, 150.0]) == pytest.approx([0.0, 0.0, 0.0, 0.0])


def test_max_drawdown_ignores_pure_deposit_flows(mock_rules: FinancialRules) -> None:
    """Pure deposits/withdrawals with unchanged economic value produce zero drawdown."""
    fy_table = _make_fy_table(mock_rules)
    calc = AdvancedAnalyticsCalculator(fy_table, mock_rules)
    dates = [date(2025, 1, 1), date(2025, 1, 2), date(2025, 1, 3)]
    df_port = pl.DataFrame({"Closing_Date": dates})
    terminals = {
        dates[0]: {"val": 100.0, "shadow_val": 100.0},
        dates[1]: {"val": 200.0, "shadow_val": 200.0},
        dates[2]: {"val": 150.0, "shadow_val": 150.0},
    }
    cashflows: list[CashflowDict] = [
        {"date": dates[1], "amount": -100.0},
        {"date": dates[2], "amount": 50.0},
    ]
    out = calc.calculate(df_port, dates, terminals, cashflows=cashflows)
    assert out["Portfolio_Max_Drawdown"].to_list() == pytest.approx([0.0, 0.0, 0.0])


# ---------------------------------------------------------------------------
# Liquidation-adjusted XIRR
# ---------------------------------------------------------------------------


def test_liquidation_adjusted_xirr_matches_reference_and_respects_null_tax() -> None:
    """Portfolio_After_Tax_XIRR matches independent XIRR and returns None when tax is null."""
    d0 = date(2024, 1, 1)
    d1 = date(2024, 7, 1)
    d2 = date(2025, 1, 1)
    cashflows: list[CashflowDict] = [
        {"date": d0, "amount": -100_000.0},
        {"date": d1, "amount": 20_000.0},
    ]
    terminals = {
        d2: {
            "val": 120_000.0,
            "shadow_val": 115_000.0,
            "after_tax_val": 112_500.0,
            "val_local": 120_000.0,
            "shadow_val_local": 115_000.0,
        }
    }
    df = PortfolioXIRRCalculator.calculate([d2], cashflows, terminals)
    expected_at = calculate_xirr([d0, d1, d2], [-100_000.0, 20_000.0, 112_500.0]).value
    assert df["Portfolio_After_Tax_XIRR"][0] == pytest.approx(expected_at)

    # Zero liquidation tax => equals raw XIRR.
    terminals_zero = {d2: {**terminals[d2], "after_tax_val": 120_000.0}}
    df_zero = PortfolioXIRRCalculator.calculate([d2], cashflows, terminals_zero)
    assert df_zero["Portfolio_After_Tax_XIRR"][0] == pytest.approx(df_zero["Portfolio_XIRR"][0])

    # Explicit None after_tax_val => Portfolio_After_Tax_XIRR must remain None.
    terminals_null: dict[date, dict[str, Any]] = {d2: {**terminals[d2], "after_tax_val": None}}
    df_null = PortfolioXIRRCalculator.calculate([d2], cashflows, terminals_null)
    assert df_null["Portfolio_After_Tax_XIRR"][0] is None


# ---------------------------------------------------------------------------
# FIRE conditional probability zero-denominator handling
# ---------------------------------------------------------------------------


def test_fire_conditional_probability_is_nan_when_no_path_reaches_fi() -> None:
    """When zero Monte Carlo paths reach FI within the horizon, probability must be NaN."""
    import numba.typed

    gens = numba.typed.List()  # pyright: ignore[reportCallIssue]
    gens.append(np.random.default_rng(42))

    tm_flat = np.array([1.0, 0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 0.0, 0.0], dtype=np.float64)
    state_params = np.array([0.05, 0.01, 0.04], dtype=np.float64)

    res = _run_mc_simulations_numba(
        pv_arr=np.array([100.0], dtype=np.float64),
        pmt_total_arr=np.array([0.0], dtype=np.float64),
        fv_total_arr=np.array([1e12], dtype=np.float64),  # Unreachable within horizon
        burn_total_arr=np.array([10.0], dtype=np.float64),
        inf_rates=np.array([0.04], dtype=np.float64),
        seed_ints=np.array([42], dtype=np.int32),
        gens=gens,  # pyright: ignore[reportUnknownArgumentType]
        iterations=16,
        max_months=12,
        vol_r=0.01,
        mean_r=0.004,
        swr=25.0,
        current_age_months_arr=np.array([360], dtype=np.int32),
        target_lifespan_months=420,
        tm_flat=tm_flat,
        state_bull_params=state_params,
        state_bear_params=state_params,
        state_stag_params=state_params,
        hc_shock_prob=0.0,
        hc_shock_min=1,
        hc_shock_max=1,
        hc_cov=0.0,
        gp_derisk_start=0,
        gp_rerisk_end=0,
        gp_base_eq=0.6,
        gp_target_eq=0.4,
        gp_dyn_debt=False,
        jump_prob_ann=0.0,
        jump_mag=0.0,
        gp_debt_ret=0.05,
        gp_debt_vol=0.01,
        gk_upper=1.2,
        gk_lower=0.8,
        gk_cut=0.9,
        gk_raise=1.1,
        inf_theta=0.1,
        inf_vol_ann=0.0,
        inf_max=0.10,
        inf_min=0.0,
        sorr_months=12,
        expense_drag=0.0,
    )
    assert res[3] is not None
    prob_success = res[3]
    assert np.isnan(prob_success[0])


# ---------------------------------------------------------------------------
# Production TaxService annual realised tax bridge & canonical eligibility
# ---------------------------------------------------------------------------


def _make_macro_df(exemption: float = 125_000.0, equity_ltcg_rate: float = 0.10) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "FY": ["2024-25", "2025-26"],
            "FY_Start_Date": ["2024-04-01", "2025-04-01"],
            "FY_End_Date": ["2025-03-31", "2026-03-31"],
            "Debt_MF_Cutoff_Date": ["2023-04-01", "2023-04-01"],
            "Equity_Listed_LTCG": [equity_ltcg_rate, equity_ltcg_rate],
            "Equity_Listed_STCG": [0.15, 0.15],
            "Equity_Unlisted_LTCG": [0.10, 0.10],
            "Equity_Unlisted_STCG": [0.30, 0.30],
            "Debt_MF_Pre_Cutoff_LTCG": [0.10, 0.10],
            "Debt_MF_Pre_Cutoff_STCG": [0.30, 0.30],
            "Debt_MF_Post_Cutoff_LTCG": [0.30, 0.30],
            "Debt_MF_Post_Cutoff_STCG": [0.30, 0.30],
            "Other_Debt_LTCG": [0.10, 0.10],
            "Other_Debt_STCG": [0.30, 0.30],
            "REIT_LTCG": [0.10, 0.10],
            "REIT_STCG": [0.15, 0.15],
            "Gold_LTCG": [0.10, 0.10],
            "Gold_STCG": [0.30, 0.30],
            "SGB_LTCG": [0.0, 0.0],
            "SGB_STCG": [0.30, 0.30],
            "Default_LTCG": [0.10, 0.10],
            "Default_STCG": [0.30, 0.30],
            "Equity_LTCG_Exemption": [exemption, exemption],
            "Risk_Free_Rate": [0.07, 0.07],
            "Inflation_Rate": [0.05, 0.05],
            "Estimated_Ordinary_Income_Tax_Rate": [0.30, 0.30],
        }
    )


def _make_empty_tax_inputs() -> tuple[pl.DataFrame, pl.DataFrame]:
    df_income = pl.DataFrame(
        schema={
            "UID": pl.String,
            "DATE": pl.Date,
            "CATEGORY_ID": pl.String,
            "BASE_AMOUNT": pl.Float64,
        }
    )
    df_sub = pl.DataFrame(
        schema={
            "UID": pl.String,
            "Tax_Income_Head": pl.String,
            "Tax_Sub_Head": pl.String,
            "Taxability": pl.String,
        }
    )
    return df_income, df_sub


def test_tax_service_applies_annual_exemption_bridge_without_mutating_silver(
    mock_rules: FinancialRules,
) -> None:
    """TaxService preserves gross Silver estimates and publishes the FY adjustment bridge."""
    rules = mock_rules.model_copy(deep=True)
    rules.assumptions.tax.investment_exclusions.stcg_sub_cat_ids = []
    rules.assumptions.tax.investment_exclusions.ltcg_sub_cat_ids = []
    rules.assumptions.tax.heads_of_income = {}
    rules.assumptions.tax.exempt_income = {}
    rules.assumptions.tax.residual_income = {}

    df_income, df_sub = _make_empty_tax_inputs()
    df_macro = _make_macro_df(exemption=125_000.0, equity_ltcg_rate=0.10)

    def _run(events: list[dict[str, object]]) -> dict[str, pl.DataFrame]:
        return TaxService(
            df_income=df_income,
            df_realized_events=pl.DataFrame(events),
            df_subcategory=df_sub,
            rules=rules,
            df_macro_parameters=df_macro,
        ).run()

    def _ev(
        ev_id: str,
        disp: date,
        gl: float,
        tax_type: str = "equity",
        tax_subtype: str = "listed",
        rate: float | None = 0.10,
    ) -> dict[str, object]:
        return {
            "Realized_Event_ID": ev_id,
            "Disposal_Date": disp,
            "Realized_Gain_Loss": gl,
            "Holding_Type": "LTCG",
            "Tax_Type": tax_type,
            "Tax_Subtype": tax_subtype,
            "Applied_Rate": rate,
            "Estimated_Tax": max(0.0, gl) * rate if rate is not None else None,
            "ISIN": "INE001",
            "Lot_ID": f"L_{ev_id}",
            "Currency_ID": "INR_INR",
        }

    # 1. Eligible ₹1L gain, ₹1.25L exemption => gross 10k, adjustment -10k, modelled 0
    r1 = _run([_ev("E1", date(2025, 6, 1), 100_000.0)])
    s1 = r1["df_p_tax_year_summary"]
    assert s1["Gross_Estimated_Investment_Tax"][0] == pytest.approx(10_000.0)
    assert s1["Annual_Exemption_Adjustment"][0] == pytest.approx(-10_000.0)
    assert s1["Total_Estimated_Investment_Tax"][0] == pytest.approx(0.0)
    assert r1["df_f_tax_events"]["Estimated_Tax"][0] == pytest.approx(10_000.0)

    # 2. Eligible ₹2L gain, ₹1.25L exemption => gross 20k, adjustment -12.5k, modelled 7.5k
    r2 = _run([_ev("E2", date(2025, 6, 1), 200_000.0)])
    s2 = r2["df_p_tax_year_summary"]
    assert s2["Gross_Estimated_Investment_Tax"][0] == pytest.approx(20_000.0)
    assert s2["Annual_Exemption_Adjustment"][0] == pytest.approx(-12_500.0)
    assert s2["Total_Estimated_Investment_Tax"][0] == pytest.approx(7_500.0)
    assert s2["Total_Indicative_Tax_Liability"][0] == pytest.approx(7_500.0)
    assert s2["Indicative_Net_Tax_Payable"][0] == pytest.approx(7_500.0)
    assert r2["df_f_tax_events"]["Estimated_Tax"][0] == pytest.approx(20_000.0)

    # 3. Eligible ₹2L gain + same-regime -₹50k loss => gross 20k, adjustment -17.5k, modelled 2.5k
    r3 = _run([_ev("E3A", date(2025, 6, 1), 200_000.0), _ev("E3B", date(2025, 7, 1), -50_000.0)])
    s3 = r3["df_p_tax_year_summary"]
    assert s3["Gross_Estimated_Investment_Tax"][0] == pytest.approx(20_000.0)
    assert s3["Annual_Exemption_Adjustment"][0] == pytest.approx(-17_500.0)
    assert s3["Total_Estimated_Investment_Tax"][0] == pytest.approx(2_500.0)

    # 4. Foreign equity ₹2L gain => no exemption, adjustment 0, modelled 20k
    r4 = _run([_ev("E4", date(2025, 6, 1), 200_000.0, tax_subtype="foreign")])
    s4 = r4["df_p_tax_year_summary"]
    assert s4["Gross_Estimated_Investment_Tax"][0] == pytest.approx(20_000.0)
    assert s4["Annual_Exemption_Adjustment"][0] == pytest.approx(0.0)
    assert s4["Total_Estimated_Investment_Tax"][0] == pytest.approx(20_000.0)

    # 5. Missing rate => incomplete estimate (NULL adjustment & total, complete=False)
    r5 = _run([_ev("E5", date(2025, 6, 1), 200_000.0, rate=None)])
    s5 = r5["df_p_tax_year_summary"]
    assert s5["Annual_Exemption_Adjustment"][0] is None
    assert s5["Total_Estimated_Investment_Tax"][0] is None
    assert s5["Investment_Tax_Estimate_Complete"][0] is False


def test_canonical_eligibility_supports_domestic_equity_mf_and_blocks_ineligible(
    mock_rules: FinancialRules,
) -> None:
    """Domestic equity MF qualifies across classifier, realised gains, liquidation tax, and harvest."""
    assert (
        classify_equity_ltcg_allowance_eligibility("Equity", "MF", "LTCG")
        == TaxAllowanceEligibility.ELIGIBLE
    )
    assert (
        classify_equity_ltcg_allowance_eligibility("Equity", "Unlisted", "LTCG")
        == TaxAllowanceEligibility.NOT_ELIGIBLE
    )
    assert (
        classify_equity_ltcg_allowance_eligibility("Equity", "US_Listed", "LTCG")
        == TaxAllowanceEligibility.NOT_ELIGIBLE
    )
    assert (
        classify_equity_ltcg_allowance_eligibility("mystery_asset", "weird", "LTCG")
        == TaxAllowanceEligibility.UNKNOWN
    )

    sub_head, known = TaxClassifier.map_quant_sub_head(
        {"Tax_Type": "Equity", "Tax_Subtype": "MF", "Holding_Type": "LTCG"}
    )
    assert known is True
    assert sub_head == "Equity_Listed_LTCG"

    fy_table = _make_fy_table(mock_rules, exemption=125_000.0, equity_ltcg_rate=0.10)
    d = date(2025, 6, 15)

    # Qualifying domestic equity MF with 1L LTCG and full 1.25L allowance => zero modelled tax
    df_mf = pl.DataFrame(
        [
            _lot_row(
                closing_date=d,
                isin="INF966L01689",
                lot_id="MF1",
                tax_type="Equity",
                tax_subtype="MF",
                unreal_ltcg=100_000.0,
            )
        ]
    )
    out_mf = allocate_portfolio_liquidation_tax(df_mf, fy_table, realized_events=[])
    assert out_mf["LTCG_Tax_If_Sold"][0] == pytest.approx(0.0)

    # Unknown classification produces explicit None tax estimate
    df_unk = pl.DataFrame(
        [
            _lot_row(
                closing_date=d,
                isin="UNK001",
                lot_id="U1",
                tax_type="mystery_asset",
                tax_subtype="weird",
                unreal_ltcg=100_000.0,
            )
        ]
    )
    out_unk = allocate_portfolio_liquidation_tax(df_unk, fy_table, realized_events=[])
    assert out_unk["LTCG_Tax_If_Sold"][0] is None
    assert out_unk["After_Tax_Close_Value"][0] is None

    # Harvest step-up recognizes domestic equity MF identically
    lf_harvest = pl.LazyFrame(
        {
            "Holding_Type": ["LTCG", "LTCG", "LTCG"],
            "TAX_TYPE": ["Equity", "Equity", "Equity"],
            "TAX_SUBTYPE": ["MF", "Listed", "Unlisted"],
            "Unrealized_LTCG": [50_000.0, 50_000.0, 50_000.0],
            "Equity_LTCG_Exemption": [125_000.0, 125_000.0, 125_000.0],
            "Unrealized_Loss": [0.0, 0.0, 0.0],
            "Days_To_LTCG": [0, 0, 0],
            "P/L": [50_000.0, 50_000.0, 50_000.0],
        }
    )
    h_res = HarvestRecommendationCalculator.calculate(lf_harvest, mock_rules).collect()
    assert h_res["Stepup_Eligible"].to_list() == [True, True, False]

    # Unlisted and foreign realised gains must NOT consume eligible annual allowance
    events = [
        _realized_event(
            disposal_date=date(2025, 5, 1),
            gain_loss=100_000.0,
            tax_type="Equity",
            tax_subtype="Unlisted",
        ),
        _realized_event(
            disposal_date=date(2025, 5, 2),
            gain_loss=100_000.0,
            tax_type="Equity",
            tax_subtype="US_Listed",
        ),
    ]
    state = build_annual_allowance_state(d, fy_table, events)
    assert isinstance(state, AnnualAllowanceState)
    assert state.eligible_realized_gains == pytest.approx(0.0)
    assert state.remaining_exemption == pytest.approx(125_000.0)
    assert state.estimate_complete is True

    class _Ctx:
        def __init__(self, t: FYMacroParametersTable) -> None:
            self.fy_table = t

    lf_base = pl.LazyFrame({"Closing_Date": [d], "Lot_Weight": [1.0]})
    rg_out = RealizedGainsCalculator(_Ctx(fy_table)).calculate(lf_base, [d], events).collect()
    assert rg_out["Equity_LTCG_Exemption"][0] == pytest.approx(125_000.0)

    # Reordered lots produce identical total allocated tax
    df_a = pl.DataFrame(
        [
            _lot_row(closing_date=d, isin="INE001", lot_id="L1", unreal_ltcg=100_000.0),
            _lot_row(
                closing_date=d, isin="INF002", lot_id="L2", tax_subtype="MF", unreal_ltcg=100_000.0
            ),
        ]
    )
    df_b = df_a.reverse()
    assert allocate_portfolio_liquidation_tax(df_a, fy_table, [])[
        "LTCG_Tax_If_Sold"
    ].sum() == pytest.approx(
        allocate_portfolio_liquidation_tax(df_b, fy_table, [])["LTCG_Tax_If_Sold"].sum()
    )


def test_gold_ddl_exposes_investment_by_portfolio_and_tax_bridge_columns() -> None:
    """Confirm Gold DDL contract matches documented table and tax bridge column names."""
    assert "CREATE TABLE IF NOT EXISTS gold.investment_by_portfolio" in GOLD_DDL
    assert "Gross_Estimated_Investment_Tax DOUBLE" in GOLD_DDL
    assert "Annual_Exemption_Adjustment DOUBLE" in GOLD_DDL


# ---------------------------------------------------------------------------
# Uncertainty propagation across TaxService bridge, liquidation, and harvest
# ---------------------------------------------------------------------------


def test_reconciliation_disposal_never_fabricates_negative_tax_in_tax_service(
    mock_rules: FinancialRules,
) -> None:
    """Normal eligible disposal + uncertain reconciliation disposal must not yield negative tax."""
    rules = mock_rules.model_copy(deep=True)
    rules.assumptions.tax.investment_exclusions.stcg_sub_cat_ids = []
    rules.assumptions.tax.investment_exclusions.ltcg_sub_cat_ids = []
    rules.assumptions.tax.heads_of_income = {}
    rules.assumptions.tax.exempt_income = {}
    rules.assumptions.tax.residual_income = {}

    df_income, df_sub = _make_empty_tax_inputs()
    df_macro = _make_macro_df(exemption=125_000.0, equity_ltcg_rate=0.10)

    df_events = pl.DataFrame(
        [
            {
                "Realized_Event_ID": "NORM_1",
                "Disposal_Date": date(2025, 6, 1),
                "Realized_Gain_Loss": 50_000.0,
                "Holding_Type": "LTCG",
                "Tax_Type": "equity",
                "Tax_Subtype": "listed",
                "Lot_Source_Type": "PURCHASE",
                "Applied_Rate": 0.10,
                "Estimated_Tax": 5_000.0,
                "ISIN": "INE001",
                "Lot_ID": "L_NORM",
                "Currency_ID": "INR_INR",
            },
            {
                "Realized_Event_ID": "RECON_1",
                "Disposal_Date": date(2025, 7, 1),
                "Realized_Gain_Loss": 200_000.0,
                "Holding_Type": "LTCG",
                "Tax_Type": "equity",
                "Tax_Subtype": "listed",
                "Lot_Source_Type": "RECONCILIATION",
                "Applied_Rate": 0.10,
                "Estimated_Tax": 20_000.0,
                "ISIN": "INE002",
                "Lot_ID": "L_RECON",
                "Currency_ID": "INR_INR",
            },
        ]
    )

    result = TaxService(
        df_income=df_income,
        df_realized_events=df_events,
        df_subcategory=df_sub,
        rules=rules,
        df_macro_parameters=df_macro,
    ).run()

    # Silver preserves both rows: normal recognised (5,000), reconciliation CHECK_REQUIRED/None.
    silver = result["df_f_tax_events"].sort("Source_ID")
    assert silver.height == 2
    assert silver.filter(pl.col("Source_ID") == "NORM_1")["Estimated_Tax"][0] == pytest.approx(
        5_000.0
    )
    assert silver.filter(pl.col("Source_ID") == "RECON_1")["Estimated_Tax"][0] is None
    assert silver.filter(pl.col("Source_ID") == "RECON_1")["Tax_Status"][0] == "CHECK_REQUIRED"

    # Gold retains recognised gross sum (5,000) and marks adjustment/totals unavailable (not -7,500).
    summary = result["df_p_tax_year_summary"]
    assert summary["Gross_Estimated_Investment_Tax"][0] == pytest.approx(5_000.0)
    assert summary["Annual_Exemption_Adjustment"][0] is None
    assert summary["Total_Estimated_Investment_Tax"][0] is None
    assert summary["Total_Indicative_Tax_Liability"][0] is None
    assert summary["Indicative_Net_Tax_Payable"][0] is None
    assert summary["Investment_Tax_Estimate_Complete"][0] is False
    assert summary["Total_Tax_Estimate_Complete"][0] is False


def test_uncertain_event_propagates_to_liquidation_gains_and_harvest_without_future_leakage(
    mock_rules: FinancialRules,
) -> None:
    """Allowance uncertainty yields NULL only on/after the uncertain event date within the same FY."""
    fy_table = _make_fy_table(mock_rules, exemption=125_000.0, equity_ltcg_rate=0.10)
    d_before = date(2025, 6, 1)
    d_after = date(2025, 8, 15)

    uncertain_events: list[RealizedEventDict] = [
        {
            "Realized_Event_ID": "UNK_1",
            "Disposal_Date": date(2025, 8, 1),
            "Realized_Gain_Loss": 80_000.0,
            "Holding_Type": "LTCG",
            "Tax_Type": "mystery_asset",
            "Tax_Subtype": "weird",
            "Applied_Rate": 0.10,
            "Estimated_Tax": 8_000.0,
        }
    ]

    # Before uncertain event: complete state and exact tax calculation.
    st_before = build_annual_allowance_state(d_before, fy_table, uncertain_events)
    assert st_before.estimate_complete is True
    assert st_before.remaining_exemption == pytest.approx(125_000.0)

    # After uncertain event: incomplete state and remaining_exemption=None.
    st_after = build_annual_allowance_state(d_after, fy_table, uncertain_events)
    assert st_after.estimate_complete is False
    assert st_after.remaining_exemption is None

    df_lots = pl.DataFrame(
        [
            _lot_row(
                closing_date=d_before,
                isin="INE001",
                lot_id="L1",
                tax_type="Equity",
                tax_subtype="Listed",
                unreal_ltcg=100_000.0,
            ),
            _lot_row(
                closing_date=d_after,
                isin="INE001",
                lot_id="L1",
                tax_type="Equity",
                tax_subtype="Listed",
                unreal_ltcg=100_000.0,
            ),
            # Non-eligible lot does NOT depend on annual equity allowance.
            _lot_row(
                closing_date=d_after,
                isin="US001",
                lot_id="L2",
                tax_type="Equity",
                tax_subtype="US_Listed",
                unreal_ltcg=100_000.0,
            ),
        ]
    )
    allocated = allocate_portfolio_liquidation_tax(df_lots, fy_table, uncertain_events)
    assert allocated.filter((pl.col("Closing_Date") == d_before) & (pl.col("ISIN") == "INE001"))[
        "LTCG_Tax_If_Sold"
    ][0] == pytest.approx(0.0)
    after_elig = allocated.filter(
        (pl.col("Closing_Date") == d_after) & (pl.col("ISIN") == "INE001")
    )
    assert after_elig["LTCG_Tax_If_Sold"][0] is None
    assert after_elig["After_Tax_Close_Value"][0] is None
    assert allocated.filter((pl.col("Closing_Date") == d_after) & (pl.col("ISIN") == "US001"))[
        "LTCG_Tax_If_Sold"
    ][0] == pytest.approx(10_000.0)

    # RealizedGainsCalculator sets Equity_LTCG_Exemption=None only on/after uncertain event.
    class _Ctx:
        def __init__(self, t: FYMacroParametersTable) -> None:
            self.fy_table = t

    lf_dates = pl.LazyFrame({"Closing_Date": [d_before, d_after], "Lot_Weight": [1.0, 1.0]})
    rg = (
        RealizedGainsCalculator(_Ctx(fy_table))
        .calculate(lf_dates, [d_before, d_after], uncertain_events)
        .collect()
        .sort("Closing_Date")
    )
    assert rg["Equity_LTCG_Exemption"][0] == pytest.approx(125_000.0)
    assert rg["Equity_LTCG_Exemption"][1] is None

    # HarvestRecommendationCalculator must NOT emit HARVEST_LTCG_EXEMPT when allowance is NULL.
    lf_harvest = pl.LazyFrame(
        {
            "Holding_Type": ["LTCG"],
            "TAX_TYPE": ["Equity"],
            "TAX_SUBTYPE": ["Listed"],
            "Unrealized_LTCG": [50_000.0],
            "Equity_LTCG_Exemption": [None],
            "Unrealized_Loss": [0.0],
            "Days_To_LTCG": [0],
            "P/L": [50_000.0],
        },
        schema_overrides={"Equity_LTCG_Exemption": pl.Float64},
    )
    h_out = HarvestRecommendationCalculator.calculate(lf_harvest, mock_rules).collect()
    assert h_out["Stepup_Eligible"][0] is None
    assert h_out["Harvest_Recommendation"][0] != "HARVEST_LTCG_EXEMPT"


def test_zero_gain_reconciliation_dust_does_not_invalidate_fy_tax_estimates(
    mock_rules: FinancialRules,
) -> None:
    """Zero-gain MF rounding/balancing reconciliation plugs stay CHECK_REQUIRED without poisoning FY tax."""
    fy_table = _make_fy_table(mock_rules, exemption=125_000.0, equity_ltcg_rate=0.10)
    d = date(2025, 6, 1)
    events: list[dict[str, object]] = [
        {
            "Realized_Event_ID": "DUST_1",
            "Disposal_Date": date(2025, 4, 16),
            "Realized_Gain_Loss": 0.0,
            "Holding_Type": "LTCG",
            "Tax_Type": "equity",
            "Tax_Subtype": "mf",
            "Lot_Source_Type": "RECONCILIATION",
            "Applied_Rate": None,
            "Estimated_Tax": None,
        },
        {
            "Realized_Event_ID": "NORM_1",
            "Disposal_Date": date(2025, 5, 1),
            "Realized_Gain_Loss": 50_000.0,
            "Holding_Type": "LTCG",
            "Tax_Type": "equity",
            "Tax_Subtype": "listed",
            "Lot_Source_Type": "PURCHASE",
            "Applied_Rate": 0.10,
            "Estimated_Tax": 5_000.0,
        },
    ]

    state = build_annual_allowance_state(d, fy_table, events)
    assert state.estimate_complete is True
    assert state.remaining_exemption == pytest.approx(75_000.0)

    fy_bridge = compute_fy_eligible_realized_tax(events, fy_table)
    assert fy_bridge["2025-26"] == pytest.approx((5_000.0, 0.0))

    df_lots = pl.DataFrame(
        [
            _lot_row(
                closing_date=d,
                isin="INE001",
                lot_id="L1",
                tax_type="equity",
                tax_subtype="listed",
                unreal_ltcg=100_000.0,
            )
        ]
    )
    out = allocate_portfolio_liquidation_tax(df_lots, fy_table, events)
    assert out["LTCG_Tax_If_Sold"][0] == pytest.approx(2_500.0)
