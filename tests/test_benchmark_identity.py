# pyright: reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false
# pyright: reportPrivateUsage=false
# pyright: reportUnknownArgumentType=false
"""Regression tests for benchmark identity isolation and deterministic Silver series."""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock, patch

import polars as pl
import pytest

from personal_finance_etl.domain.investments.valuation.benchmark import BenchmarkPriceProvider
from personal_finance_etl.domain.market.benchmarks import transform_benchmark_data
from personal_finance_etl.infrastructure.providers.market.benchmark import BenchmarkExtractor


def _make_bronze_rows() -> pl.DataFrame:
    """Two distinct benchmark IDs sharing provider ticker ^NDX."""
    return pl.DataFrame(
        {
            "Date": [
                date(2025, 1, 2),
                date(2025, 1, 2),
                date(2025, 1, 4),
            ],
            "ID": ["BENCH0005", "BENCH0008", "BENCH0005"],
            "Benchmark_Name": ["Nasdaq 100 (TRI)", "NASDAQ 100 Index", "Nasdaq 100 (TRI)"],
            "yF_Ticker": ["^NDX", "^NDX", "^NDX"],
            "CURRENCY_ID": ["INR_INR", "INR_USD", "INR_INR"],
            "Close": [100.0, 200.0, 105.0],
            "Data_Provider": ["Yahoo Finance", "Yahoo Finance", "Yahoo Finance"],
            "Extraction_Time": [
                "2025-01-05T10:00:00",
                "2025-01-05T10:00:00",
                "2025-01-05T10:00:00",
            ],
            "Requested_Start": [date(2025, 1, 1), date(2025, 1, 1), date(2025, 1, 1)],
            "Requested_End": [date(2025, 1, 5), date(2025, 1, 5), date(2025, 1, 5)],
            "Is_Closure_Gap": [False, False, False],
        }
    )


def test_shared_ticker_preserves_distinct_benchmark_ids_and_prevents_cross_fill() -> None:
    df_bronze = _make_bronze_rows()
    df_silver = transform_benchmark_data(df_bronze, date(2025, 1, 2), date(2025, 1, 4))

    b5 = df_silver.filter(pl.col("ID") == "BENCH0005").sort("Date")
    b8 = df_silver.filter(pl.col("ID") == "BENCH0008").sort("Date")

    assert b5.height == 3
    assert b8.height == 3

    # On 2025-01-02 both IDs keep their own close and currency identity
    assert b5["Close"].to_list() == [100.0, 100.0, 105.0]
    assert b8["Close"].to_list() == [200.0, 200.0, 200.0]
    assert set(b5["CURRENCY_ID"].drop_nulls().to_list()) == {"INR_INR"}
    assert set(b8["CURRENCY_ID"].drop_nulls().to_list()) == {"INR_USD"}

    # Downstream BenchmarkPriceProvider resolves each ID independently
    p5 = BenchmarkPriceProvider("BENCH0005", df_silver)
    p8 = BenchmarkPriceProvider("BENCH0008", df_silver)
    assert p5.get_bm_price(date(2025, 1, 4)) == pytest.approx(105.0)
    assert p8.get_bm_price(date(2025, 1, 4)) == pytest.approx(200.0)


def test_reordered_observations_produce_identical_deterministic_silver() -> None:
    df_a = pl.DataFrame(
        {
            "Date": [date(2025, 1, 2), date(2025, 1, 2)],
            "ID": ["BENCH0005", "BENCH0005"],
            "Benchmark_Name": ["Nasdaq 100 (TRI)", "Nasdaq 100 (TRI)"],
            "yF_Ticker": ["^NDX", "^NDX"],
            "CURRENCY_ID": ["INR_INR", "INR_INR"],
            "Close": [100.0, 101.5],
            "Extraction_Time": ["2025-01-03T08:00:00", "2025-01-03T12:00:00"],
            "Is_Closure_Gap": [False, False],
        }
    )
    df_b = df_a.reverse()

    res_a = transform_benchmark_data(df_a, date(2025, 1, 2), date(2025, 1, 2))
    res_b = transform_benchmark_data(df_b, date(2025, 1, 2), date(2025, 1, 2))

    assert res_a.equals(res_b)
    assert res_a["Close"][0] == pytest.approx(101.5)


def test_conflicting_metadata_within_same_benchmark_id_fails_closed() -> None:
    df_bad_curr = pl.DataFrame(
        {
            "Date": [date(2025, 1, 2), date(2025, 1, 3)],
            "ID": ["BENCH0005", "BENCH0005"],
            "yF_Ticker": ["^NDX", "^NDX"],
            "CURRENCY_ID": ["INR_INR", "INR_USD"],
            "Close": [100.0, 101.0],
            "Is_Closure_Gap": [False, False],
        }
    )
    with pytest.raises(ValueError, match="conflicting CURRENCY_ID"):
        transform_benchmark_data(df_bad_curr, date(2025, 1, 2), date(2025, 1, 3))


def test_cache_map_is_keyed_by_benchmark_id_not_shared_ticker() -> None:
    df_cached = pl.DataFrame(
        {
            "Date": [date(2025, 1, 2), date(2025, 1, 5)],
            "ID": ["BENCH0005", "BENCH0005"],
            "yF_Ticker": ["^NDX", "^NDX"],
        }
    )
    cache_map = BenchmarkExtractor._build_cache_map(df_cached)
    assert cache_map == {"BENCH0005": date(2025, 1, 5)}
    assert "BENCH0008" not in cache_map
    assert "^NDX" not in cache_map


def test_validate_benchmark_master_rejects_duplicates_and_warns_on_shared_ticker_currencies() -> (
    None
):
    df_dup = pl.DataFrame(
        {
            "ID": ["BENCH0005", "BENCH0005"],
            "Benchmark_Name": ["A", "B"],
            "yF_Ticker": ["^NDX", "^NDX"],
            "CURRENCY_ID": ["INR_INR", "INR_INR"],
        }
    )
    with pytest.raises(ValueError, match="duplicate benchmark ID"):
        BenchmarkExtractor._validate_benchmark_master(df_dup)

    df_empty_curr = pl.DataFrame(
        {
            "ID": ["BENCH0005"],
            "Benchmark_Name": ["A"],
            "yF_Ticker": ["^NDX"],
            "CURRENCY_ID": ["  "],
        }
    )
    with pytest.raises(ValueError, match="missing or empty CURRENCY_ID"):
        BenchmarkExtractor._validate_benchmark_master(df_empty_curr)

    df_shared = pl.DataFrame(
        {
            "ID": ["BENCH0005", "BENCH0008"],
            "Benchmark_Name": ["Nasdaq 100 (TRI)", "NASDAQ 100 Index"],
            "yF_Ticker": ["^NDX", "^NDX"],
            "CURRENCY_ID": ["INR_INR", "INR_USD"],
        }
    )
    with patch(
        "personal_finance_etl.infrastructure.providers.market.benchmark.diagnostics.warning"
    ) as mock_warn:
        BenchmarkExtractor._validate_benchmark_master(df_shared)
    mock_warn.assert_called_once()
    assert "^NDX" in mock_warn.call_args.args[1]


def test_extractor_tracks_shared_ticker_entities_by_benchmark_id() -> None:
    df_master = pl.DataFrame(
        {
            "ID": ["BENCH0005", "BENCH0008"],
            "Benchmark_Name": ["Nasdaq 100 (TRI)", "NASDAQ 100 Index"],
            "yF_Ticker": ["^NDX", "^NDX"],
            "CURRENCY_ID": ["INR_INR", "INR_USD"],
        }
    )
    df_cached = pl.DataFrame(
        {
            "Date": [date(2025, 1, 10)],
            "ID": ["BENCH0005"],
            "yF_Ticker": ["^NDX"],
            "CURRENCY_ID": ["INR_INR"],
            "Close": [100.0],
        }
    )
    cp = MagicMock()
    extractor = BenchmarkExtractor(cp=cp, max_workers=1)

    with patch(
        "personal_finance_etl.infrastructure.providers.market.benchmark.fetch_ticker_raw_history",
        return_value=(None, date(2025, 1, 1), 0, None),
    ) as mock_fetch:
        # Force early return per entity_label to inspect cache isolation cleanly
        def _side_effect(**kwargs: object) -> tuple[None, date, int, object]:
            from personal_finance_etl.contracts.extraction import (
                ExtractorEntityResult,
                ExtractorEntityStatus,
            )

            entity_id = str(kwargs["entity_label"])
            is_cached = kwargs["max_cached_date"] is not None
            return (
                None,
                date(2025, 1, 1),
                0,
                ExtractorEntityResult(
                    entity=entity_id,
                    status=(
                        ExtractorEntityStatus.CACHED
                        if is_cached
                        else ExtractorEntityStatus.NO_NEW_DATA
                    ),
                    message=entity_id,
                    attempt_count=0,
                    requested_start=date(2025, 1, 1),
                    requested_end=date(2025, 1, 10),
                ),
            )

        mock_fetch.side_effect = _side_effect
        batch = extractor.extract_benchmark_delta(
            df_m=df_master,
            global_start_date=date(2025, 1, 1),
            global_end_date=date(2025, 1, 10),
            df_bronze_cached=df_cached,
        )

    assert set(batch.requested_entities) == {"BENCH0005", "BENCH0008"}
    assert batch.cached_entities == ["BENCH0005"]
    assert batch.no_new_data_entities == ["BENCH0008"]
