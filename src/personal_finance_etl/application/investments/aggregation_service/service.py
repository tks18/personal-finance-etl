"""Portfolio aggregation and post-processing orchestration service.

Owns
----
- PostProcessor: Constructs aggregated multi-asset analytics tables across 10 dimensions
  (Lot, ISIN, Class, Subtype, Instrument Type, Sector, Industry, Geo, Country, Currency, Portfolio)
  plus realized gain events and reconciliation events.

Does not own
-------------
- Chronological per-ISIN daily simulation (owned by application.investments.isin_service).
- FIFO lot accounting and matching algorithms (owned by domain.investments.lots.fifo).
- Realized and reconciliation event conversion (owned by application.investments.aggregation_events).
- Post-processing pipeline scanning (owned by application.investments.aggregation_pipeline).
- Presentation layer report synthesis (owned by presentation).
"""

from __future__ import annotations

from datetime import date

import polars as pl

from personal_finance_etl.application.investments.aggregation_service.events import (
    build_realized_events,
    build_reconciliation_events,
)
from personal_finance_etl.application.investments.context import RunContext
from personal_finance_etl.domain.investments.contracts import (
    PipelineExecutionResult,
    TerminalValueDict,
)
from personal_finance_etl.domain.investments.performance.attribution import (
    RealizedGainsCalculator,
)
from personal_finance_etl.domain.investments.performance.xirr import (
    PortfolioXIRRCalculator,
)
from personal_finance_etl.domain.investments.portfolio.aggregation import (
    PORTFOLIO_COL_RENAMES,
    GroupProcessor,
    PortfolioWeightsCalculator,
)
from personal_finance_etl.domain.investments.portfolio.analytics import (
    AdvancedAnalyticsCalculator,
    HarvestRecommendationCalculator,
)
from personal_finance_etl.domain.investments.portfolio.liquidation_tax import (
    allocate_portfolio_liquidation_tax,
    rebuild_after_tax_terminals,
)

__all__ = ["PostProcessor"]


class PostProcessor:
    """Aggregates lot-level stream partitions into hierarchical portfolio tables.

    Owns
    ----
    - Portfolio-level and group-level XIRR / analytics calculations.
    - Projection of 13 canonical analytical tables.
    """

    def __init__(self, ctx: RunContext) -> None:
        self.ctx = ctx
        self.xirr_calc = PortfolioXIRRCalculator()
        self.analytics_calc = AdvancedAnalyticsCalculator(ctx.fy_table, ctx.rules)
        self.weights_calc = PortfolioWeightsCalculator()
        self.gains_calc = RealizedGainsCalculator(ctx)
        self.harvest_calc = HarvestRecommendationCalculator()
        self.group_calc = GroupProcessor(self.analytics_calc)

    _FX_LOCAL_COLUMNS: tuple[str, ...] = (
        "Total_Invested_Value_Local",
        "Total_Current_Value_Local",
        "Blended_FX_Buy_Rate",
        "Current_FX_Rate",
        "Currency_Appreciation_Pct",
        "XIRR_Local",
        "BM_XIRR_Local",
        "Active_Return_Local",
        "FX_XIRR_Impact",
    )

    def _compute_portfolio_level(
        self,
        unique_dates: list[date],
        pipeline_res: PipelineExecutionResult,
    ) -> pl.DataFrame:
        """Calculate portfolio-level XIRR and extended risk/performance analytics."""
        df_port = self.xirr_calc.calculate(
            unique_dates, pipeline_res.global_cf, pipeline_res.global_pt
        )
        return self.analytics_calc.calculate(
            df_port, unique_dates, pipeline_res.global_pt, pipeline_res.global_cf
        )

    def _compute_group_analytics(
        self,
        unique_dates: list[date],
        pipeline_res: PipelineExecutionResult,
    ) -> dict[str, pl.DataFrame]:
        """Compute non-additive performance and return metrics across 9 portfolio dimensions."""
        return {
            "isin": self.group_calc.run(
                unique_dates, pipeline_res.isin_cf, pipeline_res.isin_pt, "ISIN"
            ),
            "class": self.group_calc.run(
                unique_dates, pipeline_res.class_cf, pipeline_res.class_pt, "INSTRUMENT_CLASS"
            ),
            "subtype": self.group_calc.run(
                unique_dates,
                pipeline_res.subtype_cf,
                pipeline_res.subtype_pt,
                "INSTRUMENT_CLASS",
                "INSTRUMENT_SUBTYPE",
            ),
            "inst_type": self.group_calc.run(
                unique_dates,
                pipeline_res.instrument_type_cf,
                pipeline_res.instrument_type_pt,
                "INSTRUMENT_TYPE",
            ),
            "sector": self.group_calc.run(
                unique_dates, pipeline_res.sector_cf, pipeline_res.sector_pt, "SECTOR"
            ),
            "industry": self.group_calc.run(
                unique_dates, pipeline_res.industry_cf, pipeline_res.industry_pt, "INDUSTRY"
            ),
            "geo": self.group_calc.run(
                unique_dates, pipeline_res.geo_cf, pipeline_res.geo_pt, "GEO"
            ),
            "country": self.group_calc.run(
                unique_dates, pipeline_res.country_cf, pipeline_res.country_pt, "COUNTRY"
            ),
            "currency": self.group_calc.run(
                unique_dates, pipeline_res.currency_cf, pipeline_res.currency_pt, "CURRENCY_ID"
            ),
        }

    def _build_master_metadata(self) -> pl.LazyFrame:
        """Construct LazyFrame of instrument metadata with sanitized null defaults."""
        master_records = [
            {
                "ISIN": k,
                **v,
                "INSTRUMENT_NAME": v.get("INSTRUMENT_NAME") or v.get("NAME") or "Unknown",
            }
            for k, v in self.ctx.isin_master.items()
        ]
        return (
            pl.LazyFrame(master_records)
            .select(
                [
                    "ISIN",
                    "INSTRUMENT_NAME",
                    "INSTRUMENT_CLASS",
                    "INSTRUMENT_SUBTYPE",
                    "INSTRUMENT_TYPE",
                    "SECTOR",
                    "INDUSTRY",
                    "GEO",
                    "COUNTRY",
                ]
            )
            .with_columns(
                pl.col("INSTRUMENT_NAME").fill_null("Unknown"),
                pl.col("INSTRUMENT_TYPE").fill_null("Unknown"),
                pl.col("SECTOR").fill_null("Unknown"),
                pl.col("INDUSTRY").fill_null("Unknown"),
                pl.col("GEO").fill_null("Unknown"),
                pl.col("COUNTRY").fill_null("Unknown"),
            )
        )

    @staticmethod
    def _level_aggregation_expressions() -> list[pl.Expr]:
        """Construct standard aggregation expressions for rolling up lot-level investment metrics.

        Returns
        -------
        list[pl.Expr]
            List of Polars aggregation expressions for financial metrics.
        """
        return [
            pl.col("Buy_Value").sum().alias("Total_Invested_Value"),
            pl.col("Close_Value").sum().alias("Total_Current_Value"),
            pl.col("Buy_Value_Local").sum().alias("Total_Invested_Value_Local"),
            pl.col("Close_Value_Local").sum().alias("Total_Current_Value_Local"),
            pl.col("Asset_PnL").sum().alias("Asset_PnL"),
            pl.col("Forex_PnL").sum().alias("Forex_PnL"),
            pl.col("Quantity").sum().alias("Total_Quantity"),
            pl.col("ISIN").n_unique().alias("Total_Stocks"),
            pl.col("Unrealized_Gain").sum().alias("Unrealized_Gain"),
            pl.col("Unrealized_Loss").sum().alias("Unrealized_Loss"),
            pl.col("FY_Realized_Gain").sum().alias("FY_Realized_Gain"),
            pl.col("FY_Realized_Loss").sum().alias("FY_Realized_Loss"),
            pl.col("FY_Realized_Net_PnL").sum().alias("FY_Realized_Net_PnL"),
        ]

    def _aggregate_level(
        self,
        lazy_df_agg: pl.LazyFrame,
        group_cols: list[str],
    ) -> pl.LazyFrame:
        """Roll up active lot positions into additive group-level financial metrics."""
        select_cols = list(
            set(
                group_cols
                + [
                    "ISIN",
                    "Quantity",
                    "Buy_Value",
                    "Close_Value",
                    "Buy_Value_Local",
                    "Close_Value_Local",
                    "Asset_PnL",
                    "Forex_PnL",
                    "Unrealized_Gain",
                    "Unrealized_Loss",
                    "FY_Realized_Gain",
                    "FY_Realized_Loss",
                    "FY_Realized_Net_PnL",
                ]
            )
        )
        base = (
            lazy_df_agg.select(select_cols)
            .group_by(group_cols)
            .agg(self._level_aggregation_expressions())
            .with_columns(
                (pl.col("Total_Current_Value") - pl.col("Total_Invested_Value")).alias(
                    "Unrealized_PL"
                )
            )
        )
        return base.with_columns(
            pl.when(pl.col("Total_Invested_Value") > 0)
            .then(pl.col("Unrealized_PL") / pl.col("Total_Invested_Value"))
            .otherwise(0.0)
            .alias("Absolute_Return"),
            pl.when(pl.col("Unrealized_PL") != 0.0)
            .then(pl.col("Forex_PnL") / pl.col("Unrealized_PL"))
            .otherwise(0.0)
            .alias("Forex_Contribution_Pct"),
            pl.when(pl.col("Total_Invested_Value_Local") > 0)
            .then(pl.col("Total_Invested_Value") / pl.col("Total_Invested_Value_Local"))
            .otherwise(1.0)
            .alias("Blended_FX_Buy_Rate"),
            pl.when(pl.col("Total_Current_Value_Local") > 0)
            .then(pl.col("Total_Current_Value") / pl.col("Total_Current_Value_Local"))
            .otherwise(1.0)
            .alias("Current_FX_Rate"),
        ).with_columns(
            pl.when(pl.col("Blended_FX_Buy_Rate") > 0)
            .then((pl.col("Current_FX_Rate") / pl.col("Blended_FX_Buy_Rate")) - 1.0)
            .otherwise(0.0)
            .alias("Currency_Appreciation_Pct")
        )

    def _apply_weights_and_prune(
        self,
        lf: pl.LazyFrame,
        group_col: str,
    ) -> pl.LazyFrame:
        """Calculate relative portfolio weight and prune local FX columns for non-currency dimensions."""
        lf = lf.with_columns(
            (
                pl.col("Total_Current_Value")
                / pl.col("Total_Current_Value").sum().over("Closing_Date")
            ).alias("Weight")
        ).drop(["annualized_twr", "bm_annualized_twr"], strict=False)

        if group_col not in ("ISIN", "CURRENCY_ID", "COUNTRY"):
            lf = lf.drop(list(self._FX_LOCAL_COLUMNS), strict=False)

        return lf

    def _build_isin_table(
        self,
        lazy_df_agg: pl.LazyFrame,
        group_isin: pl.DataFrame,
    ) -> pl.LazyFrame:
        """Construct ISIN-level aggregated analytical table."""
        metrics = (
            lazy_df_agg.select(
                [
                    "Closing_Date",
                    "ISIN",
                    "INSTRUMENT_NAME",
                    "INSTRUMENT_CLASS",
                    "INSTRUMENT_TYPE",
                    "INSTRUMENT_SUBTYPE",
                    "SECTOR",
                    "COUNTRY",
                    "GEO",
                    "CAGR",
                    "BM_CAGR",
                    "Is_Lagging_Benchmark",
                    "LTCG_Tax_If_Sold",
                    "STCG_Tax_If_Sold",
                    "Holding_Type",
                    "Unrealized_LTCG",
                    "Unrealized_STCG",
                    "Unrealized_LTCL",
                    "Unrealized_STCL",
                    "Outperforming_Lot_Ratio",
                ]
            )
            .group_by(["Closing_Date", "ISIN"])
            .agg(
                pl.col("INSTRUMENT_NAME").first(),
                pl.col("INSTRUMENT_CLASS").first(),
                pl.col("INSTRUMENT_TYPE").first(),
                pl.col("INSTRUMENT_SUBTYPE").first(),
                pl.col("SECTOR").first(),
                pl.col("COUNTRY").first(),
                pl.col("GEO").first(),
                pl.col("CAGR").first(),
                pl.col("BM_CAGR").first(),
                pl.col("Is_Lagging_Benchmark").first(),
                self._tax_if_sold_component_expr(
                    "LTCG_Tax_If_Sold",
                    "STCG",
                    {"LTCG_Tax_If_Sold", "Holding_Type"},
                ),
                self._tax_if_sold_component_expr(
                    "STCG_Tax_If_Sold",
                    "LTCG",
                    {"STCG_Tax_If_Sold", "Holding_Type"},
                ),
                pl.col("Unrealized_LTCG").sum(),
                pl.col("Unrealized_STCG").sum(),
                pl.col("Unrealized_LTCL").sum(),
                pl.col("Unrealized_STCL").sum(),
                pl.col("Outperforming_Lot_Ratio").first(),
            )
        )
        base = (
            self._aggregate_level(lazy_df_agg, ["Closing_Date", "ISIN"])
            .join(metrics, on=["Closing_Date", "ISIN"], how="left")
            .join(group_isin.lazy(), on=["Closing_Date", "ISIN"], how="left")
        )
        return self._apply_weights_and_prune(base, "ISIN")

    def _build_dimensional_tables(
        self,
        lazy_df_agg: pl.LazyFrame,
        groups: dict[str, pl.DataFrame],
    ) -> dict[str, pl.LazyFrame]:
        """Construct 8 aggregated dimensional slice tables."""

        def _build_dim(
            dim_df: pl.DataFrame, group_cols: list[str], weight_key: str
        ) -> pl.LazyFrame:
            base = self._aggregate_level(lazy_df_agg, group_cols)
            if not dim_df.is_empty():
                base = base.join(dim_df.lazy(), on=group_cols, how="left")
            return self._apply_weights_and_prune(base, weight_key)

        return {
            "class": _build_dim(
                groups["class"], ["Closing_Date", "INSTRUMENT_CLASS"], "INSTRUMENT_CLASS"
            ),
            "subtype": _build_dim(
                groups["subtype"],
                ["Closing_Date", "INSTRUMENT_CLASS", "INSTRUMENT_SUBTYPE"],
                "INSTRUMENT_SUBTYPE",
            ),
            "inst_type": _build_dim(
                groups["inst_type"], ["Closing_Date", "INSTRUMENT_TYPE"], "INSTRUMENT_TYPE"
            ),
            "sector": _build_dim(groups["sector"], ["Closing_Date", "SECTOR"], "SECTOR"),
            "industry": _build_dim(groups["industry"], ["Closing_Date", "INDUSTRY"], "INDUSTRY"),
            "geo": _build_dim(groups["geo"], ["Closing_Date", "GEO"], "GEO"),
            "country": _build_dim(groups["country"], ["Closing_Date", "COUNTRY"], "COUNTRY"),
            "currency": _build_dim(
                groups["currency"], ["Closing_Date", "CURRENCY_ID"], "CURRENCY_ID"
            ),
        }

    @staticmethod
    def _tax_if_sold_component_expr(
        col_name: str,
        non_applicable_holding_type: str,
        schema_names: set[str],
    ) -> pl.Expr:
        """Aggregate a lot-level tax-if-sold component without masking missing estimates."""
        if col_name not in schema_names:
            return pl.lit(None, dtype=pl.Float64).alias(col_name)

        applicable = (
            pl.col("Holding_Type").fill_null("") != non_applicable_holding_type
            if "Holding_Type" in schema_names
            else pl.lit(True)
        )
        missing_applicable_count = (applicable & pl.col(col_name).is_null()).sum()
        known_sum = pl.when(applicable).then(pl.col(col_name)).otherwise(0.0).sum().fill_null(0.0)
        return (
            pl.when(missing_applicable_count == 0)
            .then(known_sum)
            .otherwise(pl.lit(None, dtype=pl.Float64))
            .cast(pl.Float64)
            .alias(col_name)
        )

    def _build_portfolio_table(
        self,
        lazy_df_agg: pl.LazyFrame,
        df_port: pl.DataFrame,
    ) -> pl.LazyFrame:
        """Construct portfolio-wide aggregate table."""
        base_port = (
            self._aggregate_level(lazy_df_agg, ["Closing_Date"])
            .join(
                df_port.lazy().rename(PORTFOLIO_COL_RENAMES),
                on=["Closing_Date"],
                how="left",
            )
            .with_columns(pl.lit(1.0).alias("Weight"))
            .drop(list(self._FX_LOCAL_COLUMNS), strict=False)
        )

        schema_names = set(lazy_df_agg.collect_schema().names())

        # Portfolio Concentration (Top 1, 5, 10 weights, HHI, and Effective Holdings Count)
        if "Close_Value" in schema_names and "ISIN" in schema_names:
            isin_weights = (
                lazy_df_agg.group_by(["Closing_Date", "ISIN"])
                .agg(pl.col("Close_Value").sum().fill_null(0.0).alias("ISIN_Val"))
                .with_columns(
                    pl.when(pl.col("ISIN_Val").sum().over("Closing_Date") > 0)
                    .then(pl.col("ISIN_Val") / pl.col("ISIN_Val").sum().over("Closing_Date"))
                    .otherwise(0.0)
                    .alias("w")
                )
                .sort(["Closing_Date", "w"], descending=[False, True])
            )
            concentration = (
                isin_weights.group_by("Closing_Date")
                .agg(
                    pl.col("w").slice(0, 1).sum().fill_null(0.0).alias("Top1_Holding_Weight"),
                    pl.col("w").slice(0, 5).sum().fill_null(0.0).alias("Top5_Holdings_Weight"),
                    pl.col("w").slice(0, 10).sum().fill_null(0.0).alias("Top10_Holdings_Weight"),
                    (pl.col("w") ** 2).sum().fill_null(0.0).alias("HHI_Score"),
                )
                .with_columns(
                    pl.when(pl.col("HHI_Score") > 0.0)
                    .then(1.0 / pl.col("HHI_Score"))
                    .otherwise(0.0)
                    .alias("Effective_Holdings_Count")
                )
            )
        else:
            concentration = base_port.select("Closing_Date").with_columns(
                pl.lit(0.0).alias("Top1_Holding_Weight"),
                pl.lit(0.0).alias("Top5_Holdings_Weight"),
                pl.lit(0.0).alias("Top10_Holdings_Weight"),
                pl.lit(0.0).alias("HHI_Score"),
                pl.lit(0.0).alias("Effective_Holdings_Count"),
            )

        # LTCG Maturity Ladder (aggregates by Days_To_LTCG)
        if (
            "Close_Value" in schema_names
            and "Holding_Type" in schema_names
            and "Days_To_LTCG" in schema_names
        ):
            ladder_days = self.ctx.rules.assumptions.tax.ltcg_maturity_ladder_days
            d0, d1, d2, d3 = ladder_days[0], ladder_days[1], ladder_days[2], ladder_days[3]
            ltcg_ladder = lazy_df_agg.group_by("Closing_Date").agg(
                pl.col("Close_Value")
                .filter(
                    (pl.col("Holding_Type").fill_null("") == "STCG")
                    & (pl.col("Days_To_LTCG").fill_null(0) > 0)
                    & (pl.col("Days_To_LTCG").fill_null(0) <= d0)
                )
                .sum()
                .fill_null(0.0)
                .alias("LTCG_Maturing_30D"),
                pl.col("Close_Value")
                .filter(
                    (pl.col("Holding_Type").fill_null("") == "STCG")
                    & (pl.col("Days_To_LTCG").fill_null(0) > d0)
                    & (pl.col("Days_To_LTCG").fill_null(0) <= d1)
                )
                .sum()
                .fill_null(0.0)
                .alias("LTCG_Maturing_90D"),
                pl.col("Close_Value")
                .filter(
                    (pl.col("Holding_Type").fill_null("") == "STCG")
                    & (pl.col("Days_To_LTCG").fill_null(0) > d1)
                    & (pl.col("Days_To_LTCG").fill_null(0) <= d2)
                )
                .sum()
                .fill_null(0.0)
                .alias("LTCG_Maturing_180D"),
                pl.col("Close_Value")
                .filter(
                    (pl.col("Holding_Type").fill_null("") == "STCG")
                    & (pl.col("Days_To_LTCG").fill_null(0) > d2)
                    & (pl.col("Days_To_LTCG").fill_null(0) <= d3)
                )
                .sum()
                .fill_null(0.0)
                .alias("LTCG_Maturing_365D"),
                pl.col("Close_Value")
                .filter(pl.col("Holding_Type").fill_null("") == "LTCG")
                .sum()
                .fill_null(0.0)
                .alias("LTCG_Mature_Value"),
            )
        else:
            ltcg_ladder = base_port.select("Closing_Date").with_columns(
                pl.lit(0.0).alias("LTCG_Maturing_30D"),
                pl.lit(0.0).alias("LTCG_Maturing_90D"),
                pl.lit(0.0).alias("LTCG_Maturing_180D"),
                pl.lit(0.0).alias("LTCG_Maturing_365D"),
                pl.lit(0.0).alias("LTCG_Mature_Value"),
            )

        tax_exposure = (
            lazy_df_agg.group_by("Closing_Date")
            .agg(
                self._tax_if_sold_component_expr("LTCG_Tax_If_Sold", "STCG", schema_names),
                self._tax_if_sold_component_expr("STCG_Tax_If_Sold", "LTCG", schema_names),
            )
            .with_columns(
                pl.when(
                    pl.col("LTCG_Tax_If_Sold").is_not_null()
                    & pl.col("STCG_Tax_If_Sold").is_not_null()
                )
                .then(pl.col("LTCG_Tax_If_Sold") + pl.col("STCG_Tax_If_Sold"))
                .otherwise(pl.lit(None, dtype=pl.Float64))
                .cast(pl.Float64)
                .alias("Total_Tax_If_Sold")
            )
        )

        return (
            base_port.join(concentration, on=["Closing_Date"], how="left")
            .join(ltcg_ladder, on=["Closing_Date"], how="left")
            .join(tax_exposure, on=["Closing_Date"], how="left")
            .with_columns(
                pl.col("Top1_Holding_Weight").fill_null(0.0),
                pl.col("Top5_Holdings_Weight").fill_null(0.0),
                pl.col("Top10_Holdings_Weight").fill_null(0.0),
                pl.col("HHI_Score").fill_null(0.0),
                pl.col("Effective_Holdings_Count").fill_null(0.0),
                pl.col("LTCG_Maturing_30D").fill_null(0.0),
                pl.col("LTCG_Maturing_90D").fill_null(0.0),
                pl.col("LTCG_Maturing_180D").fill_null(0.0),
                pl.col("LTCG_Maturing_365D").fill_null(0.0),
                pl.col("LTCG_Mature_Value").fill_null(0.0),
            )
        )

    @staticmethod
    def _merge_after_tax_terminals(
        base_terminals: (
            dict[str, dict[date, TerminalValueDict]] | dict[str, dict[date, dict[str, float]]]
        ),
        updated_after_tax: dict[str, dict[date, float | None]],
    ) -> dict[str, dict[date, dict[str, float | None]]]:
        """Return terminal maps with worker after_tax_val replaced by portfolio-allocated values."""
        merged: dict[str, dict[date, dict[str, float | None]]] = {}
        all_keys = set(base_terminals.keys()) | set(updated_after_tax.keys())
        for key in all_keys:
            orig_by_date = base_terminals.get(key, {})
            new_by_date = updated_after_tax.get(key, {})
            merged_dates: dict[date, dict[str, float | None]] = {}
            for d, entry in orig_by_date.items():
                copied: dict[str, float | None] = {
                    k: float(v) if isinstance(v, (int, float)) else None for k, v in entry.items()
                }
                copied["after_tax_val"] = new_by_date[d] if d in new_by_date else 0.0
                merged_dates[d] = copied
            for d, at_val in new_by_date.items():
                if d not in merged_dates:
                    merged_dates[d] = {
                        "val": 0.0,
                        "shadow_val": 0.0,
                        "val_local": 0.0,
                        "shadow_val_local": 0.0,
                        "after_tax_val": at_val,
                    }
            merged[key] = merged_dates
        return merged

    def _rebuild_pipeline_terminals(
        self,
        df_lots_with_meta: pl.DataFrame,
        pipeline_res: PipelineExecutionResult,
    ) -> tuple[
        dict[date, dict[str, float | None]],
        dict[str, dict[str, dict[date, dict[str, float | None]]]],
    ]:
        """Rebuild portfolio and group after_tax_val terminals from allocated lot values."""
        port_at = rebuild_after_tax_terminals(df_lots_with_meta, None).get("__portfolio__", {})
        updated_global_pt: dict[date, dict[str, float | None]] = {}
        for d, entry in pipeline_res.global_pt.items():
            copied: dict[str, float | None] = {k: float(v) for k, v in entry.items()}
            copied["after_tax_val"] = port_at[d] if d in port_at else 0.0
            updated_global_pt[d] = copied
        for d, at_val in port_at.items():
            if d not in updated_global_pt:
                updated_global_pt[d] = {
                    "val": 0.0,
                    "shadow_val": 0.0,
                    "val_local": 0.0,
                    "shadow_val_local": 0.0,
                    "after_tax_val": at_val,
                }

        dim_specs: tuple[
            tuple[
                str,
                dict[str, dict[date, TerminalValueDict]] | dict[str, dict[date, dict[str, float]]],
                str,
                str | None,
            ],
            ...,
        ] = (
            ("isin", pipeline_res.isin_pt, "ISIN", None),
            ("class", pipeline_res.class_pt, "INSTRUMENT_CLASS", None),
            ("subtype", pipeline_res.subtype_pt, "INSTRUMENT_CLASS", "INSTRUMENT_SUBTYPE"),
            ("inst_type", pipeline_res.instrument_type_pt, "INSTRUMENT_TYPE", None),
            ("sector", pipeline_res.sector_pt, "SECTOR", None),
            ("industry", pipeline_res.industry_pt, "INDUSTRY", None),
            ("geo", pipeline_res.geo_pt, "GEO", None),
            ("country", pipeline_res.country_pt, "COUNTRY", None),
            ("currency", pipeline_res.currency_pt, "CURRENCY_ID", None),
        )
        updated_groups = {
            name: self._merge_after_tax_terminals(
                base_map,
                rebuild_after_tax_terminals(
                    df_lots_with_meta, col, secondary_group_col=secondary_col
                ),
            )
            for name, base_map, col, secondary_col in dim_specs
        }
        return updated_global_pt, updated_groups

    def run(
        self,
        lazy_df: pl.LazyFrame,
        unique_dates: list[date],
        pipeline_res: PipelineExecutionResult,
    ) -> dict[str, pl.LazyFrame]:
        """Calculate portfolio metrics and lazily attach them to the lot-level DataFrame.

        Applies taxpayer-wide shared annual LTCG exemption allocation after FY realised
        gain enrichment and before rebuilding portfolio, ISIN, and group after-tax
        terminals and liquidation-adjusted XIRR metrics.
        """
        lazy_df = self.weights_calc.calculate(lazy_df)
        lazy_df = self.gains_calc.calculate(lazy_df, unique_dates, pipeline_res.global_re)

        master_cols = self._build_master_metadata()
        df_lots_with_meta = lazy_df.join(master_cols, on="ISIN", how="left").collect()
        df_lots_with_meta = allocate_portfolio_liquidation_tax(
            df_lots_with_meta, self.ctx.fy_table, pipeline_res.global_re
        )

        # Rebuild after_tax_val terminals from canonical allocated lot values before XIRR.
        global_pt_updated, group_pt_updated = self._rebuild_pipeline_terminals(
            df_lots_with_meta, pipeline_res
        )

        df_port = self.xirr_calc.calculate(
            unique_dates,
            pipeline_res.global_cf,
            global_pt_updated,  # type: ignore[arg-type]
        )
        df_port = self.analytics_calc.calculate(
            df_port,
            unique_dates,
            global_pt_updated,  # type: ignore[arg-type]
            pipeline_res.global_cf,
        )

        groups = {
            "isin": self.group_calc.run(
                unique_dates,
                pipeline_res.isin_cf,
                group_pt_updated["isin"],  # type: ignore[arg-type]
                "ISIN",
            ),
            "class": self.group_calc.run(
                unique_dates,
                pipeline_res.class_cf,
                group_pt_updated["class"],  # type: ignore[arg-type]
                "INSTRUMENT_CLASS",
            ),
            "subtype": self.group_calc.run(
                unique_dates,
                pipeline_res.subtype_cf,
                group_pt_updated["subtype"],  # type: ignore[arg-type]
                "INSTRUMENT_CLASS",
                "INSTRUMENT_SUBTYPE",
            ),
            "inst_type": self.group_calc.run(
                unique_dates,
                pipeline_res.instrument_type_cf,
                group_pt_updated["inst_type"],  # type: ignore[arg-type]
                "INSTRUMENT_TYPE",
            ),
            "sector": self.group_calc.run(
                unique_dates,
                pipeline_res.sector_cf,
                group_pt_updated["sector"],  # type: ignore[arg-type]
                "SECTOR",
            ),
            "industry": self.group_calc.run(
                unique_dates,
                pipeline_res.industry_cf,
                group_pt_updated["industry"],  # type: ignore[arg-type]
                "INDUSTRY",
            ),
            "geo": self.group_calc.run(
                unique_dates,
                pipeline_res.geo_cf,
                group_pt_updated["geo"],  # type: ignore[arg-type]
                "GEO",
            ),
            "country": self.group_calc.run(
                unique_dates,
                pipeline_res.country_cf,
                group_pt_updated["country"],  # type: ignore[arg-type]
                "COUNTRY",
            ),
            "currency": self.group_calc.run(
                unique_dates,
                pipeline_res.currency_cf,
                group_pt_updated["currency"],  # type: ignore[arg-type]
                "CURRENCY_ID",
            ),
        }

        # Propagate corrected ISIN liquidation-adjusted XIRR back to lot snapshots.
        master_added_cols = [
            "INSTRUMENT_NAME",
            "INSTRUMENT_CLASS",
            "INSTRUMENT_SUBTYPE",
            "INSTRUMENT_TYPE",
            "SECTOR",
            "INDUSTRY",
            "GEO",
            "COUNTRY",
        ]
        isin_at_xirr = groups["isin"]
        if not isin_at_xirr.is_empty() and "After_Tax_XIRR" in isin_at_xirr.columns:
            df_lots_with_meta = df_lots_with_meta.drop("After_Tax_XIRR", strict=False).join(
                isin_at_xirr.select(["Closing_Date", "ISIN", "After_Tax_XIRR"]),
                on=["Closing_Date", "ISIN"],
                how="left",
            )

        lazy_df_agg = self.harvest_calc.calculate(df_lots_with_meta.lazy(), rules=self.ctx.rules)
        lazy_df_out = lazy_df_agg.drop(master_added_cols, strict=False)

        f_tf_isin = self._build_isin_table(lazy_df_agg, groups["isin"])
        dim_tables = self._build_dimensional_tables(lazy_df_agg, groups)
        f_tf_port = self._build_portfolio_table(lazy_df_agg, df_port)

        df_re = build_realized_events(pipeline_res)
        df_recon = build_reconciliation_events(pipeline_res, self.ctx.run_id)

        return {
            "df_f_investment_analytics_lot": lazy_df_out,
            "df_f_investment_realized_events": df_re,
            "df_f_investment_reconciliation_events": df_recon,
            "df_f_investment_analytics_isin": f_tf_isin,
            "df_f_investment_analytics_subtype": dim_tables["subtype"],
            "df_f_investment_analytics_class": dim_tables["class"],
            "df_f_investment_analytics_instrument_type": dim_tables["inst_type"],
            "df_f_investment_analytics_sector": dim_tables["sector"],
            "df_f_investment_analytics_industry": dim_tables["industry"],
            "df_f_investment_analytics_geo": dim_tables["geo"],
            "df_f_investment_analytics_country": dim_tables["country"],
            "df_f_investment_analytics_currency": dim_tables["currency"],
            "df_f_investment_analytics_portfolio": f_tf_port,
        }
