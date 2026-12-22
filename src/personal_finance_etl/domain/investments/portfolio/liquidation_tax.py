"""Taxpayer-wide annual equity LTCG exemption and liquidation-tax allocation.

Owns
----
- Explicit domestic listed equity and qualifying equity-oriented MF LTCG eligibility.
- Canonical taxpayer-wide AnnualAllowanceState per FY and evaluation date.
- Deterministic proportional allocation of shared annual LTCG exemption across open lots.
- Date-keyed after-tax terminal rebuilding for portfolio, ISIN, and dimensional analytics.
- FY-level modelled realised eligible equity LTCG tax summary aligned with Silver recognition.

Does not own
-------------
- Pre-tax FIFO lot matching, cost basis, or disposal event generation (owned by lots.fifo).
- Statutory tax return preparation, slab interactions, surcharge, or carry-forward losses.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

import polars as pl

from personal_finance_etl.domain.common.dates import get_fy_start_year, to_date_obj
from personal_finance_etl.domain.investments.contracts import RealizedEventDict
from personal_finance_etl.domain.market.macro import FYMacroParametersTable
from personal_finance_etl.domain.tax.classification import (
    TaxAllowanceEligibility,
    classify_equity_ltcg_allowance_eligibility,
)

__all__ = [
    "AnnualAllowanceState",
    "allocate_portfolio_liquidation_tax",
    "build_annual_allowance_state",
    "compute_fy_eligible_realized_tax",
    "is_eligible_equity_ltcg",
    "rebuild_after_tax_terminals",
]


@dataclass(frozen=True)
class AnnualAllowanceState:
    """Canonical taxpayer-wide annual equity LTCG allowance state for an FY and date."""

    financial_year: str
    as_of_date: date
    annual_exemption: float
    eligible_realized_gains: float
    eligible_realized_losses: float
    remaining_exemption: float | None
    estimate_complete: bool


def is_eligible_equity_ltcg(
    tax_type: str | None,
    tax_subtype: str | None,
    holding_type: str | None,
) -> bool:
    """Return True only when canonical eligibility resolves to ELIGIBLE."""
    return (
        classify_equity_ltcg_allowance_eligibility(tax_type, tax_subtype, holding_type)
        == TaxAllowanceEligibility.ELIGIBLE
    )


def _is_reconciliation_event(event: Mapping[str, object]) -> bool:
    """Return True when a realised disposal originates from a reconciliation lot."""
    return str(event.get("Lot_Source_Type") or "").strip().upper() == "RECONCILIATION"


def _is_check_required_event(event: Mapping[str, object]) -> bool:
    """Return True when a realised disposal carries an explicit CHECK_REQUIRED status."""
    return str(event.get("Tax_Status") or "").strip().upper() == "CHECK_REQUIRED"


def _is_material_uncertain_event(event: Mapping[str, object]) -> bool:
    """Return True when a reconciliation/CHECK_REQUIRED event carries non-zero gain/loss.

    Zero-gain fractional dust and balancing reconciliation plugs (abs(gain_loss) <= 1e-8)
    remain marked CHECK_REQUIRED in Silver for audit visibility, but consume zero annual
    allowance and must not invalidate an entire FY's tax or liquidation estimates.
    """
    if not (_is_reconciliation_event(event) or _is_check_required_event(event)):
        return False
    return abs(_finite_float(event.get("Realized_Gain_Loss"), default=0.0)) > 1e-8


def _finite_rate(value: object) -> float | None:
    """Return a valid finite tax rate in [0, 1], or None if missing or invalid."""
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, (int, float, str)):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed) or parsed < 0.0 or parsed > 1.0:
        return None
    return parsed


def _finite_float(value: object, default: float = 0.0) -> float:
    """Parse a numeric value into a finite float, falling back to default."""
    if value is None or isinstance(value, bool):
        return default
    if not isinstance(value, (int, float, str)):
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return parsed if math.isfinite(parsed) else default


def _optional_nonnegative_finite_float(value: object) -> float | None:
    """Parse a numeric value into a finite non-negative float, or None if invalid/missing."""
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, (int, float, str)):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed) or parsed < 0.0:
        return None
    return parsed


def _as_date_obj(value: object) -> date | None:
    """Safely convert an arbitrary object to a date using to_date_obj."""
    if value is None or isinstance(value, (str, date)):
        return to_date_obj(value)
    return None


def build_annual_allowance_state(
    as_of_date: date,
    fy_table: FYMacroParametersTable,
    realized_events: Sequence[RealizedEventDict] | Sequence[Mapping[str, object]],
) -> AnnualAllowanceState:
    """Build the single canonical annual allowance state for one FY and evaluation date.

    Only inspects realised events within the same Indian FY on or before ``as_of_date``.
    Marks ``estimate_complete=False`` and ``remaining_exemption=None`` when any such event
    has ``UNKNOWN`` eligibility or is an eligible reconciliation/CHECK_REQUIRED disposal.
    """
    fy_sy = get_fy_start_year(as_of_date)
    fy_str = f"{fy_sy}-{str(fy_sy + 1)[-2:]}"
    exemption = float(fy_table.get_equity_ltcg_exemption(date(fy_sy, 4, 1)))

    gains = 0.0
    losses = 0.0
    complete = True
    for event in realized_events:
        disp_date = _as_date_obj(event.get("Disposal_Date"))
        if disp_date is None or get_fy_start_year(disp_date) != fy_sy or disp_date > as_of_date:
            continue
        eligibility = classify_equity_ltcg_allowance_eligibility(
            str(event.get("Tax_Type") or ""),
            str(event.get("Tax_Subtype") or ""),
            str(event.get("Holding_Type") or ""),
        )
        if eligibility == TaxAllowanceEligibility.UNKNOWN:
            complete = False
            continue
        if eligibility != TaxAllowanceEligibility.ELIGIBLE:
            continue
        if _is_reconciliation_event(event) or _is_check_required_event(event):
            if _is_material_uncertain_event(event):
                complete = False
            continue
        gl = _finite_float(event.get("Realized_Gain_Loss"), default=0.0)
        if gl >= 0.0:
            gains += gl
        else:
            losses += gl

    remaining: float | None
    if complete:
        net_realized = gains + losses
        remaining = round(max(0.0, exemption - max(0.0, net_realized)), 4)
    else:
        remaining = None

    return AnnualAllowanceState(
        financial_year=fy_str,
        as_of_date=as_of_date,
        annual_exemption=exemption,
        eligible_realized_gains=round(gains, 4),
        eligible_realized_losses=round(losses, 4),
        remaining_exemption=remaining,
        estimate_complete=complete,
    )


def compute_fy_eligible_realized_tax(
    realized_events: Sequence[RealizedEventDict] | Sequence[Mapping[str, object]],
    fy_table: FYMacroParametersTable,
) -> dict[str, tuple[float, float | None]]:
    """Compute (gross_recognized_eligible_tax, modelled_annual_tax) per FY.

    Uses the exact same recognition population as Silver tax events: uncertain
    reconciliation disposals, CHECK_REQUIRED events, UNKNOWN eligibility, and
    missing/invalid rates or estimated taxes are excluded from the recognised
    calculation and mark that FY's modelled annual tax as ``None`` (incomplete)
    rather than fabricating a negative or zero tax estimate.
    """
    grouped: dict[int, list[Mapping[str, object]]] = defaultdict(list)
    incomplete_fys: set[int] = set()
    for event in realized_events:
        disp_date = _as_date_obj(event.get("Disposal_Date"))
        if disp_date is None:
            continue
        fy_sy = get_fy_start_year(disp_date)
        eligibility = classify_equity_ltcg_allowance_eligibility(
            str(event.get("Tax_Type") or ""),
            str(event.get("Tax_Subtype") or ""),
            str(event.get("Holding_Type") or ""),
        )
        if eligibility == TaxAllowanceEligibility.UNKNOWN:
            incomplete_fys.add(fy_sy)
            continue
        if eligibility != TaxAllowanceEligibility.ELIGIBLE:
            continue
        if _is_reconciliation_event(event) or _is_check_required_event(event):
            if _is_material_uncertain_event(event):
                incomplete_fys.add(fy_sy)
            continue

        rate = _finite_rate(event.get("Applied_Rate"))
        if rate is None:
            incomplete_fys.add(fy_sy)
            continue
        if "Estimated_Tax" in event:
            est_tax = _optional_nonnegative_finite_float(event.get("Estimated_Tax"))
            if est_tax is None:
                incomplete_fys.add(fy_sy)
                continue

        grouped[fy_sy].append(event)

    out: dict[str, tuple[float, float | None]] = {}
    for fy_sy in sorted(set(grouped.keys()) | incomplete_fys):
        fy_str = f"{fy_sy}-{str(fy_sy + 1)[-2:]}"
        events = grouped.get(fy_sy, [])
        gross_tax = sum(_finite_float(e.get("Estimated_Tax"), 0.0) for e in events)
        if fy_sy in incomplete_fys:
            out[fy_str] = (round(gross_tax, 4), None)
            continue
        net_gain = sum(_finite_float(e.get("Realized_Gain_Loss"), 0.0) for e in events)
        exemption = float(fy_table.get_equity_ltcg_exemption(date(fy_sy, 4, 1)))
        rates = {_finite_rate(e.get("Applied_Rate")) for e in events}
        valid_rates = {r for r in rates if r is not None}
        if len(valid_rates) != 1 or None in rates:
            out[fy_str] = (round(gross_tax, 4), None)
        else:
            rate = next(iter(valid_rates))
            out[fy_str] = (round(gross_tax, 4), round(rate * max(0.0, net_gain - exemption), 4))
    return out


def _allocate_date_group(
    rows: list[dict[str, object]],
    closing_date: date,
    fy_table: FYMacroParametersTable,
    realized_events: Sequence[RealizedEventDict] | Sequence[Mapping[str, object]],
) -> tuple[list[float | None], list[float | None], list[float | None], list[float | None]]:
    """Allocate LTCG/STCG tax-if-sold and after-tax values for a single closing date."""
    n = len(rows)
    ltcg_taxes: list[float | None] = [0.0] * n
    stcg_taxes: list[float | None] = [0.0] * n

    allowance_state = build_annual_allowance_state(closing_date, fy_table, realized_events)
    exemption = allowance_state.annual_exemption
    realized_net = (
        allowance_state.eligible_realized_gains + allowance_state.eligible_realized_losses
    )

    eligible_pos_indices: list[int] = []
    eligible_rates: set[float | None] = set()

    for idx, row in enumerate(rows):
        holding = str(row.get("Holding_Type") or "")
        tax_type = str(row.get("TAX_TYPE") or "")
        tax_subtype = str(row.get("TAX_SUBTYPE") or "")
        rate = _finite_rate(row.get("Tax_Rate"))
        unreal_ltcg = max(0.0, _finite_float(row.get("Unrealized_LTCG"), 0.0))
        unreal_stcg = max(0.0, _finite_float(row.get("Unrealized_STCG"), 0.0))

        if holding == "LTCG":
            eligibility = classify_equity_ltcg_allowance_eligibility(tax_type, tax_subtype, holding)
            if eligibility == TaxAllowanceEligibility.UNKNOWN:
                ltcg_taxes[idx] = None if unreal_ltcg > 0.0 else 0.0
            elif eligibility == TaxAllowanceEligibility.ELIGIBLE:
                if unreal_ltcg > 0.0:
                    eligible_pos_indices.append(idx)
                    eligible_rates.add(rate)
                else:
                    ltcg_taxes[idx] = 0.0
            else:
                ltcg_taxes[idx] = (
                    None
                    if (rate is None and unreal_ltcg > 0.0)
                    else round(unreal_ltcg * (rate or 0.0), 4)
                )
            stcg_taxes[idx] = 0.0
        elif holding == "STCG":
            ltcg_taxes[idx] = 0.0
            stcg_taxes[idx] = (
                None
                if (rate is None and unreal_stcg > 0.0)
                else round(unreal_stcg * (rate or 0.0), 4)
            )
        else:
            ltcg_taxes[idx] = None if unreal_ltcg > 0.0 else 0.0
            stcg_taxes[idx] = None if unreal_stcg > 0.0 else 0.0

    if eligible_pos_indices:
        valid_rates = {r for r in eligible_rates if r is not None}
        if not allowance_state.estimate_complete or None in eligible_rates or len(valid_rates) != 1:
            for idx in eligible_pos_indices:
                ltcg_taxes[idx] = None
        else:
            rate = next(iter(valid_rates))
            gains = [
                max(0.0, _finite_float(rows[idx].get("Unrealized_LTCG"), 0.0))
                for idx in eligible_pos_indices
            ]
            total_gain = sum(gains)
            total_incremental_tax = rate * (
                max(0.0, realized_net + total_gain - exemption) - max(0.0, realized_net - exemption)
            )
            total_rounded = round(total_incremental_tax, 4)
            allocated_sum = 0.0
            last_pos = len(eligible_pos_indices) - 1
            for pos, idx in enumerate(eligible_pos_indices):
                if pos == last_pos:
                    ltcg_taxes[idx] = round(max(0.0, total_rounded - allocated_sum), 4)
                else:
                    share = round(total_rounded * (gains[pos] / total_gain), 4)
                    ltcg_taxes[idx] = share
                    allocated_sum += share

    after_tax_pls: list[float | None] = []
    after_tax_cvs: list[float | None] = []
    for idx, row in enumerate(rows):
        l_tax = ltcg_taxes[idx]
        s_tax = stcg_taxes[idx]
        if l_tax is None or s_tax is None:
            after_tax_pls.append(None)
            after_tax_cvs.append(None)
        else:
            total_tax = l_tax + s_tax
            pnl = _finite_float(row.get("P/L"), 0.0)
            close_val = _finite_float(row.get("Close_Value"), 0.0)
            after_tax_pls.append(round(pnl - total_tax, 4))
            after_tax_cvs.append(round(close_val - total_tax, 4))

    return ltcg_taxes, stcg_taxes, after_tax_pls, after_tax_cvs


def allocate_portfolio_liquidation_tax(
    df_lots: pl.DataFrame,
    fy_table: FYMacroParametersTable,
    realized_events: Sequence[RealizedEventDict] | Sequence[Mapping[str, object]],
) -> pl.DataFrame:
    """Recompute lot-level liquidation taxes using one shared annual eligible equity allowance.

    Preserves all pre-tax quantities, prices, cost basis, close values, and P/L untouched.
    Propagates uncertainty (``None``) to allowance-dependent eligible open lots whenever
    ``AnnualAllowanceState.estimate_complete`` is False for that closing date.
    """
    if df_lots.is_empty():
        return df_lots

    required = {
        "Closing_Date",
        "ISIN",
        "Lot_ID",
        "Holding_Type",
        "TAX_TYPE",
        "TAX_SUBTYPE",
        "Tax_Rate",
        "Unrealized_LTCG",
        "Unrealized_STCG",
        "P/L",
        "Close_Value",
    }
    if not required.issubset(set(df_lots.columns)):
        return df_lots

    df_sorted = df_lots.sort(["Closing_Date", "ISIN", "Lot_ID"])

    all_ltcg_tax: list[float | None] = []
    all_stcg_tax: list[float | None] = []
    all_at_pl: list[float | None] = []
    all_at_cv: list[float | None] = []

    current_date: date | None = None
    bucket: list[dict[str, object]] = []

    def _flush() -> None:
        if current_date is None or not bucket:
            return
        lt, st, atp, atc = _allocate_date_group(bucket, current_date, fy_table, realized_events)
        all_ltcg_tax.extend(lt)
        all_stcg_tax.extend(st)
        all_at_pl.extend(atp)
        all_at_cv.extend(atc)

    for row in df_sorted.to_dicts():
        row_date = _as_date_obj(row.get("Closing_Date"))
        if row_date != current_date:
            _flush()
            current_date = row_date
            bucket = [row]
        else:
            bucket.append(row)
    _flush()

    return df_sorted.with_columns(
        pl.Series("LTCG_Tax_If_Sold", all_ltcg_tax, dtype=pl.Float64),
        pl.Series("STCG_Tax_If_Sold", all_stcg_tax, dtype=pl.Float64),
        pl.Series("After_Tax_PL", all_at_pl, dtype=pl.Float64),
        pl.Series("After_Tax_Close_Value", all_at_cv, dtype=pl.Float64),
    )


def rebuild_after_tax_terminals(
    df_lots_with_meta: pl.DataFrame,
    group_col: str | None,
    *,
    secondary_group_col: str | None = None,
) -> dict[str, dict[date, float | None]]:
    """Aggregate corrected After_Tax_Close_Value by group key and Closing_Date.

    Propagates None whenever any lot inside a (group, Closing_Date) bucket has a null
    After_Tax_Close_Value so incomplete tax estimates never silently collapse to zero.
    """
    if df_lots_with_meta.is_empty() or "After_Tax_Close_Value" not in df_lots_with_meta.columns:
        return {}

    keys: list[str] = ["Closing_Date"]
    if group_col is not None:
        keys.append(group_col)
    if secondary_group_col is not None:
        keys.append(secondary_group_col)

    agg = (
        df_lots_with_meta.group_by(keys)
        .agg(
            pl.col("After_Tax_Close_Value").is_null().sum().alias("_null_cnt"),
            pl.col("After_Tax_Close_Value").sum().alias("_sum_val"),
        )
        .with_columns(
            pl.when(pl.col("_null_cnt") == 0)
            .then(pl.col("_sum_val"))
            .otherwise(pl.lit(None, dtype=pl.Float64))
            .alias("after_tax_val")
        )
    )

    result: dict[str, dict[date, float | None]] = defaultdict(dict)
    for row in agg.to_dicts():
        d_obj = _as_date_obj(row.get("Closing_Date"))
        if d_obj is None:
            continue
        if group_col is None:
            key = "__portfolio__"
        elif secondary_group_col is not None:
            key = f"{row.get(group_col, 'Unknown')}___{row.get(secondary_group_col, 'Unknown')}"
        else:
            key = str(row.get(group_col, "Unknown"))
        val = row.get("after_tax_val")
        result[key][d_obj] = float(val) if val is not None else None
    return dict(result)
