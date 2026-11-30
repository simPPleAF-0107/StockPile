"""
StockPile — Phase 1 Stage 1.2 Corporate Actions, Normalization, Market Cap & Fundamental Lineage Tests

Covers:
1. Corporate actions validation, ratios, dividends, rights/merger/symbol_change, duplicates & conflicts
2. Point-in-time backward OHLCV adjustment, raw immutability, inverse volume, turnover invariance, cutoff safety
3. Cash-dividend execution separation vs total-return price normalization
4. Point-in-time historical market capitalization & Decimal precision
5. Revision-aware Fundamental lineage, consolidation separation, post-15:30 IST rule, missing vs 0, legacy handling
6. PostgreSQL Stage 1.2 constraints, atomic CSV batches, rejection counts, offline providers & API endpoints
"""
from __future__ import annotations

import os
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import numpy as np
import pandas as pd
import pytest
from dotenv import dotenv_values
from httpx import ASGITransport
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.core.market_calendar import IST
from backend.app.core.security import hash_password
from backend.app.data.ingestion.batches import (
    ingest_corporate_actions_csv_batch,
    ingest_fundamentals_csv_batch,
    ingest_market_cap_csv_batch,
)
from backend.app.data.ingestion.csv_loader import (
    parse_corporate_actions_csv,
    parse_fundamentals_csv,
    parse_market_cap_csv,
)
from backend.app.data.ingestion.fundamental_loader import (
    effective_publication_trading_date,
    get_point_in_time_fundamentals,
    ingest_fundamentals,
    select_point_in_time_fundamentals,
)
from backend.app.data.ingestion.instrument_loader import ingest_instruments
from backend.app.data.ingestion.market_cap import (
    build_market_cap_records_as_of,
    compute_point_in_time_market_cap,
    get_market_cap_as_of,
    ingest_market_cap_history,
)
from backend.app.data.ingestion.price_loader import ingest_ohlcv
from backend.app.data.normalization import (
    DIVIDEND_CASH_POLICY_VERSION,
    NORMALIZATION_METHODOLOGY_VERSION,
    adjust_ohlcv_as_of,
    bonus_terms_to_ratio,
    compute_action_ratio,
    compute_cash_dividend_payouts,
    ingest_corporate_actions,
    validate_corporate_actions,
)
from backend.app.data.providers.local_csv import LocalCSVDataProvider
from backend.app.data.providers.synthetic import (
    SYNTHETIC_PROVIDER_SOURCE,
    SyntheticResearchProvider,
)
from backend.app.data.validation.validators import FundamentalValidator
from backend.app.database.models.fundamental import Fundamental, QuarterlyResult
from backend.app.database.models.instrument import Exchange
from backend.app.database.models.market_data import (
    CorporateAction,
    DailyReturn,
    IngestionBatch,
    MarketCapHistory,
    MarketPrice,
)
from backend.app.database.models.user import User
from backend.app.database.session import get_db
from backend.app.engines.fundamental.engine import altman_z_score, piotroski_f_score_detailed
from backend.app.main import app
from backend.app.services.analysis_service import AnalysisService, bundle_to_response_dict


def _get_test_db_sync_url() -> str | None:
    raw = os.environ.get("TEST_DATABASE_URL") or dotenv_values(".env").get("TEST_DATABASE_URL")
    if not raw:
        return None
    url = make_url(raw).set(drivername="postgresql+psycopg2").render_as_string(hide_password=False)
    if "stockpile_test_db" not in url:
        raise RuntimeError("Refusing to run Stage 1.2 DB tests outside stockpile_test_db")
    return url


def _get_test_db_async_url() -> str | None:
    raw = os.environ.get("TEST_DATABASE_URL") or dotenv_values(".env").get("TEST_DATABASE_URL")
    if not raw:
        return None
    url = make_url(raw).set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)
    if "stockpile_test_db" not in url:
        raise RuntimeError("Refusing to run Stage 1.2 DB tests outside stockpile_test_db")
    return url


@pytest.fixture(scope="module")
def pg_test_engine():
    url = _get_test_db_sync_url()
    if url is None:
        pytest.skip("TEST_DATABASE_URL not configured")
    eng = create_engine(url, future=True)
    try:
        with eng.connect():
            pass
    except Exception as exc:
        pytest.skip(f"PostgreSQL test database unreachable: {exc}")
    yield eng
    eng.dispose()


def _sample_prices() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"date": date(2024, 7, 11), "open": 200.0, "high": 206.0, "low": 198.0, "close": 204.0, "volume": 1000},
            {"date": date(2024, 7, 12), "open": 204.0, "high": 210.0, "low": 202.0, "close": 208.0, "volume": 1500},
            # ex_date 2024-07-15 (2:1 split -> raw open/close ~ 104)
            {"date": date(2024, 7, 15), "open": 104.0, "high": 107.0, "low": 102.0, "close": 105.0, "volume": 3000},
            {"date": date(2024, 7, 16), "open": 105.0, "high": 108.0, "low": 103.0, "close": 106.0, "volume": 3200},
            # ex_date 2024-08-20 (1:1 bonus => expansion ratio 2:1 -> raw ~ 53)
            {"date": date(2024, 8, 20), "open": 53.0, "high": 55.0, "low": 52.0, "close": 54.0, "volume": 6400},
            {"date": date(2024, 8, 21), "open": 54.0, "high": 56.0, "low": 53.0, "close": 55.0, "volume": 6000},
        ]
    )


class TestCorporateActionsAndNormalization:
    def test_validation_ratios_duplicates_and_action_combinations(self):
        # Bonus 1:1 => share expansion factor 2/1; fractional split 3:2 exact Decimal
        num, den = bonus_terms_to_ratio(1, 1)
        assert (num, den) == (Decimal("2.000000"), Decimal("1.000000"))
        assert compute_action_ratio(num, den) == Decimal("2")
        assert compute_action_ratio("3", "2") == Decimal("1.5")

        valid = validate_corporate_actions(
            [
                {
                    "symbol": "TESTCO",
                    "action_type": "SPLIT",
                    "ex_date": date(2024, 7, 15),
                    "record_date": date(2024, 7, 15),
                    "ratio_numerator": Decimal("2"),
                    "ratio_denominator": Decimal("1"),
                },
                {
                    "symbol": "TESTCO",
                    "action_type": "DIVIDEND",
                    "ex_date": date(2024, 8, 1),
                    "record_date": date(2024, 8, 2),
                    "cash_amount": Decimal("5.50"),
                },
                {
                    "symbol": "TESTCO",
                    "action_type": "RIGHTS",
                    "ex_date": date(2024, 9, 1),
                    "ratio_numerator": Decimal("1.2"),
                    "ratio_denominator": Decimal("1"),
                    "cash_amount": Decimal("120"),
                },
                {
                    "symbol": "TESTCO",
                    "action_type": "MERGER",
                    "ex_date": date(2024, 10, 1),
                    "ratio_numerator": Decimal("3"),
                    "ratio_denominator": Decimal("2"),
                    "notes": "Merged entity swap 3:2",
                },
                {
                    "symbol": "TESTCO",
                    "action_type": "SYMBOL_CHANGE",
                    "ex_date": date(2024, 11, 1),
                    "notes": "OLDCO -> TESTCO",
                },
            ]
        )
        assert valid.valid is True
        assert len(valid.valid_records) == 5

        bad_cases = [
            {"action_type": "UNKNOWN", "ex_date": date(2024, 1, 5)},
            {"action_type": "SPLIT", "ex_date": date(2024, 1, 5), "ratio_numerator": 2},
            {"action_type": "SPLIT", "ex_date": date(2024, 1, 5), "ratio_numerator": 1, "ratio_denominator": 1},
            {"action_type": "SPLIT", "ex_date": date(2024, 1, 5), "ratio_numerator": 2, "ratio_denominator": 1, "cash_amount": 5},
            {"action_type": "BONUS", "ex_date": date(2024, 1, 5), "ratio_numerator": 1, "ratio_denominator": 2},
            {"action_type": "DIVIDEND", "ex_date": date(2024, 1, 5), "cash_amount": 0},
            {"action_type": "DIVIDEND", "ex_date": date(2024, 1, 5), "cash_amount": float("nan")},
            {"action_type": "DIVIDEND", "ex_date": date(2024, 1, 5), "cash_amount": True},
            {"action_type": "DIVIDEND", "ex_date": date(2024, 1, 5), "cash_amount": 5, "ratio_numerator": 2, "ratio_denominator": 1},
            {"action_type": "SPLIT", "ex_date": date(2024, 1, 10), "record_date": date(2024, 1, 9), "ratio_numerator": 2, "ratio_denominator": 1},
            {"action_type": "SYMBOL_CHANGE", "ex_date": date(2024, 1, 5), "notes": "   "},
            {"action_type": "SYMBOL_CHANGE", "ex_date": date(2024, 1, 5), "ratio_numerator": 2, "ratio_denominator": 1, "notes": "rename"},
        ]
        for bad in bad_cases:
            res = validate_corporate_actions([bad])
            assert res.valid is False, f"Expected failure for {bad}"

        dup = validate_corporate_actions(
            [
                {"symbol": "ABC", "action_type": "SPLIT", "ex_date": date(2024, 5, 10), "ratio_numerator": 2, "ratio_denominator": 1},
                {"symbol": "ABC", "action_type": "SPLIT", "ex_date": date(2024, 5, 10), "ratio_numerator": 5, "ratio_denominator": 1},
            ]
        )
        assert dup.valid is False
        assert dup.rejected_count == 1

    def test_backward_ohlcv_adjustment_sequential_cutoff_and_immutability(self):
        raw_df = _sample_prices()
        raw_df["is_synthetic"] = True
        raw_df["source"] = "synthetic_test"
        snapshot = raw_df.copy(deep=True)

        actions_df = pd.DataFrame(
            [
                {
                    "action_type": "SPLIT",
                    "ex_date": date(2024, 7, 15),
                    "ratio_numerator": Decimal("2"),
                    "ratio_denominator": Decimal("1"),
                    "source": "synthetic_test",
                    "is_synthetic": True,
                },
                {
                    "action_type": "BONUS",
                    "ex_date": date(2024, 8, 20),
                    "ratio_numerator": Decimal("2"),
                    "ratio_denominator": Decimal("1"),
                    "source": "synthetic_test",
                    "is_synthetic": True,
                },
            ]
        )

        # 1) As of BEFORE split ex_date (2024-07-12 < 2024-07-15): ZERO adjustment, future bars dropped
        pre_split, pre_meta = adjust_ohlcv_as_of(
            raw_df, actions_df, evaluation_date=date(2024, 7, 12), return_metadata=True
        )
        assert len(pre_split) == 2
        assert pre_meta.actions_applied_count == 0
        assert pre_meta.actions_ignored_future_count == 2
        assert pre_split["close"].tolist() == [204.0, 208.0]
        assert pre_split["volume"].tolist() == [1000.0, 1500.0]

        # 2) As of between split and bonus (2024-07-16): ONLY 2:1 split applies to < 2024-07-15
        mid, mid_meta = adjust_ohlcv_as_of(
            raw_df, actions_df, evaluation_date=date(2024, 7, 16), return_metadata=True
        )
        assert mid_meta.actions_applied_count == 1
        assert mid_meta.actions_ignored_future_count == 1
        # 2024-07-12 bar scaled by 0.5 price, 2x volume; 2024-07-15 ex_date bar unadjusted!
        assert mid.loc[1, "close"] == pytest.approx(104.0)
        assert mid.loc[1, "volume"] == pytest.approx(3000.0)
        assert mid.loc[2, "close"] == pytest.approx(105.0)
        assert mid.loc[2, "volume"] == pytest.approx(3000.0)

        # 3) As of 2024-08-21: cumulative 0.25 before split, 0.5 between split & bonus, 1.0 on/after bonus
        full, full_meta = adjust_ohlcv_as_of(
            raw_df, actions_df, evaluation_date=date(2024, 8, 21), return_metadata=True
        )
        full_repeat = adjust_ohlcv_as_of(raw_df, actions_df, evaluation_date=date(2024, 8, 21))
        pd.testing.assert_frame_equal(full, full_repeat)

        assert full_meta.actions_applied_count == 2
        assert full_meta.methodology_version == NORMALIZATION_METHODOLOGY_VERSION
        assert full_meta.is_synthetic is True
        assert full["close"].tolist() == pytest.approx([51.0, 52.0, 52.5, 53.0, 54.0, 55.0])
        assert full["volume"].tolist() == pytest.approx([4000.0, 6000.0, 6000.0, 6400.0, 6400.0, 6000.0])

        # Turnover invariance: close_adj * volume_adj == raw_close * raw_volume
        raw_turn = full["raw_close"] * full["raw_volume"]
        adj_turn = full["close"] * full["volume"]
        assert np.allclose(raw_turn.to_numpy(), adj_turn.to_numpy(), rtol=1e-9, atol=1e-4)
        # OHLC envelope preserved
        assert (full["high"] >= full[["open", "close"]].max(axis=1)).all()
        assert (full["low"] <= full[["open", "close"]].min(axis=1)).all()
        # Caller DataFrame completely unmutated
        pd.testing.assert_frame_equal(raw_df, snapshot)

        # Empty-window cutoff preserves full normalized schema cleanly
        before_all = adjust_ohlcv_as_of(raw_df, actions_df, evaluation_date=date(2020, 1, 1))
        assert before_all.empty and {"raw_close", "adjustment_factor", "price_series_type"}.issubset(before_all.columns)

    def test_dividend_total_return_vs_execution_cash_and_fail_closed_types(self):
        prices = pd.DataFrame(
            [
                {"date": date(2024, 11, 14), "open": 98.0, "high": 102.0, "low": 97.0, "close": 100.0, "volume": 1000},
                {"date": date(2024, 11, 18), "open": 95.0, "high": 97.0, "low": 94.0, "close": 95.0, "volume": 1200},
            ]
        )
        actions = pd.DataFrame(
            [
                {
                    "action_type": "DIVIDEND",
                    "ex_date": date(2024, 11, 18),
                    "record_date": date(2024, 11, 19),
                    "cash_amount": Decimal("5.0000"),
                },
                {
                    "action_type": "SYMBOL_CHANGE",
                    "ex_date": date(2024, 11, 19),
                    "notes": "OLD -> NEW",
                },
            ]
        )

        # Price-only mode MUST NOT fold cash dividend into prices
        po_df, po_meta = adjust_ohlcv_as_of(
            prices, actions, evaluation_date=date(2024, 11, 20), mode="split_bonus_only", return_metadata=True
        )
        assert po_df.loc[0, "close"] == pytest.approx(100.0)
        assert po_df["price_series_type"].iloc[0] == "SPLIT_BONUS_ADJUSTED"
        assert any("split_bonus_only" in w for w in po_meta.warnings)

        # Total-return mode applies (100 - 5)/100 = 0.95 to bars < ex_date, keeps volume unchanged
        tr_df = adjust_ohlcv_as_of(
            prices, actions, evaluation_date=date(2024, 11, 20), mode="total_return"
        )
        assert tr_df["price_series_type"].iloc[0] == "TOTAL_RETURN_ADJUSTED"
        assert tr_df.loc[0, "close"] == pytest.approx(95.0)
        assert tr_df.loc[0, "volume"] == pytest.approx(1000.0)

        # Cash-dividend execution credits strictly depend on holding BEFORE ex_date
        payouts = compute_cash_dividend_payouts(
            actions.to_dict(orient="records"),
            holdings_before_ex_date={date(2024, 11, 14): 15},
        )
        assert len(payouts) == 1
        assert payouts[0].eligible_shares == 15
        assert payouts[0].cash_credit_inr == Decimal("75.00")
        assert payouts[0].credit_date == date(2024, 11, 19)
        assert payouts[0].policy == DIVIDEND_CASH_POLICY_VERSION

        # Bought ON ex_date receives 0 dividend credit
        ex_day_buyer = compute_cash_dividend_payouts(
            actions.to_dict(orient="records"),
            holdings_before_ex_date={date(2024, 11, 18): 15},
        )
        assert ex_day_buyer == []

        # RIGHTS / MERGER fail closed in price adjuster (cannot infer TERP silently)
        for bad_type, extra in (
            ("RIGHTS", {"ratio_numerator": 1.2, "ratio_denominator": 1, "cash_amount": 50}),
            ("MERGER", {"notes": "Stock merger", "ratio_numerator": 3, "ratio_denominator": 2}),
        ):
            with pytest.raises(ValueError, match="fail-closed"):
                adjust_ohlcv_as_of(
                    prices,
                    [{"action_type": bad_type, "ex_date": date(2024, 11, 18), **extra}],
                    evaluation_date=date(2024, 11, 20),
                )


class TestHistoricalMarketCapAndFundamentalsLineage:
    def test_point_in_time_market_cap_math_and_missing_shares_rejection(self):
        mcap = compute_point_in_time_market_cap("123.4567", 1_000_005)
        # 123.4567 * 1,000,005 = 123,457,317.2835 -> 123457317.28 ROUND_HALF_UP
        assert mcap == Decimal("123457317.28")

        records = build_market_cap_records_as_of(
            price_rows=[
                {"trading_date": date(2024, 6, 3), "close": Decimal("100.0000")},
                {"trading_date": date(2024, 7, 16), "close": Decimal("50.0000")},
            ],
            share_snapshots=[
                {"effective_date": date(2024, 3, 31), "shares_outstanding": 1_000_000},
                {"effective_date": date(2024, 7, 15), "shares_outstanding": 2_000_000},
            ],
        )
        assert records[0]["shares_outstanding"] == 1_000_000
        assert records[0]["market_cap_inr"] == Decimal("100000000.00")
        assert records[1]["shares_outstanding"] == 2_000_000
        assert records[1]["market_cap_inr"] == Decimal("100000000.00")

        # Must refuse computing market cap for a date prior to any known historical shares snapshot
        with pytest.raises(ValueError, match="refusing forward share backfill"):
            build_market_cap_records_as_of(
                price_rows=[{"trading_date": date(2024, 1, 2), "close": Decimal("90.0")}],
                share_snapshots=[{"effective_date": date(2024, 3, 31), "shares_outstanding": 1_000_000}],
            )

        with pytest.raises(ValueError):
            compute_point_in_time_market_cap("100.0", -5)
        with pytest.raises(ValueError):
            compute_point_in_time_market_cap("nan", 100)

    def test_ist_cutoff_restatements_consolidation_missing_vs_zero_and_legacy(self):
        # 15:29 IST Friday 2024-05-24 -> visible 2024-05-24
        fri_before = datetime(2024, 5, 24, 15, 29, tzinfo=IST)
        assert effective_publication_trading_date(fri_before) == date(2024, 5, 24)

        # 15:30 IST Friday 2024-05-24 -> shifts across weekend to Monday 2024-05-27
        fri_close = datetime(2024, 5, 24, 15, 30, tzinfo=IST)
        assert effective_publication_trading_date(fri_close) == date(2024, 5, 27)

        # 15:45 IST Thursday 2024-08-14 -> 2024-08-15 is Independence Day holiday -> Friday 2024-08-16!
        pre_holiday = datetime(2024, 8, 14, 15, 45, tzinfo=IST)
        assert effective_publication_trading_date(pre_holiday) == date(2024, 8, 16)

        filings = [
            {
                "fiscal_year": 2024,
                "fiscal_quarter": None,
                "filing_revision": 1,
                "is_consolidated": True,
                "is_restated": False,
                "is_synthetic": False,
                "period_end_date": date(2024, 3, 31),
                "published_at": datetime(2024, 5, 24, 15, 30, tzinfo=IST),  # visible 2024-05-27
                "net_profit": 1000.0,
                "debt_to_equity": 0.0,  # Genuine zero != missing None
            },
            {
                "fiscal_year": 2024,
                "fiscal_quarter": None,
                "filing_revision": 2,
                "is_consolidated": True,
                "is_restated": True,
                "is_synthetic": False,
                "period_end_date": date(2024, 3, 31),
                "published_at": datetime(2024, 8, 14, 15, 45, tzinfo=IST),  # visible 2024-08-16
                "net_profit": 880.0,
                "debt_to_equity": 0.0,
            },
            {
                "fiscal_year": 2024,
                "fiscal_quarter": None,
                "filing_revision": 1,
                "is_consolidated": False,
                "is_restated": False,
                "is_synthetic": False,
                "period_end_date": date(2024, 3, 31),
                "published_at": datetime(2024, 5, 24, 10, 0, tzinfo=IST),  # standalone visible 2024-05-24
                "net_profit": 700.0,
            },
            {
                "fiscal_year": 2023,
                "fiscal_quarter": None,
                "filing_revision": 1,
                "is_consolidated": True,
                "is_restated": False,
                "is_synthetic": False,
                "period_end_date": date(2023, 3, 31),
                "published_at": None,  # Legacy missing timestamp
                "net_profit": 650.0,
            },
        ]

        # On 2024-05-24: consolidated rev1 (post-15:30) NOT visible yet; legacy 2023 excluded!
        vis_may24, warn_may24 = select_point_in_time_fundamentals(
            filings, date(2024, 5, 24), consolidation_mode="consolidated"
        )
        assert vis_may24 == []
        assert any("Excluded 1 legacy" in w for w in warn_may24)

        # Standalone mode on 2024-05-24 sees ONLY standalone row (never mixes consolidated)
        vis_standalone, _ = select_point_in_time_fundamentals(
            filings, date(2024, 5, 24), consolidation_mode="standalone"
        )
        assert len(vis_standalone) == 1
        assert vis_standalone[0]["net_profit"] == 700.0

        # On 2024-05-27 -> sees consolidated rev=1 (net_profit=1000, genuine zero debt_to_equity=0.0)
        vis_may27, _ = select_point_in_time_fundamentals(
            filings, date(2024, 5, 27), consolidation_mode="consolidated"
        )
        assert len(vis_may27) == 1
        assert vis_may27[0]["filing_revision"] == 1
        assert vis_may27[0]["net_profit"] == 1000.0
        assert vis_may27[0]["debt_to_equity"] == 0.0

        # On 2024-08-14 & 2024-08-15 (holiday!) -> still sees rev=1, NOT rev=2!
        vis_aug15, _ = select_point_in_time_fundamentals(
            filings, date(2024, 8, 15), consolidation_mode="consolidated"
        )
        assert vis_aug15[0]["filing_revision"] == 1

        # On 2024-08-16 -> sees restated rev=2 (net_profit=880)
        vis_aug16, _ = select_point_in_time_fundamentals(
            filings, date(2024, 8, 16), consolidation_mode="consolidated"
        )
        assert vis_aug16[0]["filing_revision"] == 2
        assert vis_aug16[0]["net_profit"] == 880.0

        # Opt-in legacy fallback includes 2023 ONLY with explicit NON_PIT_LEGACY_ROW warning
        vis_legacy, warn_legacy = select_point_in_time_fundamentals(
            filings,
            date(2024, 8, 16),
            consolidation_mode="consolidated",
            allow_legacy_without_published_at=True,
        )
        assert [r["fiscal_year"] for r in vis_legacy] == [2024, 2023]
        assert any("NON_PIT_LEGACY_ROW" in w for w in warn_legacy)

        # FundamentalValidator rejects published_at < period_end_date and rev1+is_restated
        val = FundamentalValidator()
        bad_pub = val.validate(
            {
                "roe": 15.0,
                "pe_ratio": 20.0,
                "eps": 10.0,
                "period_end_date": date(2024, 3, 31),
                "published_at": datetime(2024, 3, 30, 12, 0, tzinfo=IST),
            }
        )
        assert bad_pub.valid is False
        assert any("precedes period_end_date" in e for e in bad_pub.errors)

        bad_rev = val.validate({"roe": 15.0, "filing_revision": 1, "is_restated": True})
        assert bad_rev.valid is False

        zero_ok = val.validate({"roe": 0.0, "debt_to_equity": 0.0, "eps": 0.0, "pe_ratio": 20.0})
        assert zero_ok.valid is True


class TestPostgreSQLStage12SchemaAndPersistence:
    def test_postgres_schema_constraints_and_models_export(self, pg_test_engine):
        insp = inspect(pg_test_engine)
        tables = set(insp.get_table_names())
        assert {"corporate_actions", "market_cap_history", "fundamentals", "quarterly_results"}.issubset(tables)
        fund_cols = {c["name"] for c in insp.get_columns("fundamentals")}
        assert {
            "filing_revision",
            "is_consolidated",
            "is_restated",
            "is_synthetic",
            "total_assets",
            "current_assets",
            "current_liabilities",
            "long_term_debt",
            "total_liabilities",
            "retained_earnings",
            "operating_cash_flow",
            "gross_profit",
            "shares_outstanding",
            "source",
            "retrieved_at",
        }.issubset(fund_cols)
        assert QuarterlyResult.__tablename__ == "quarterly_results"

    def test_corporate_actions_market_cap_and_fundamental_db_lifecycle(self, pg_test_engine):
        with pg_test_engine.connect() as conn:
            tx = conn.begin()
            try:
                with Session(bind=conn) as session:
                    ingest_instruments(
                        session,
                        [
                            {
                                "symbol": "S12_TEST",
                                "exchange": Exchange.NSE,
                                "isin": "IN9120P01011",
                                "company_name": "Stage 1.2 Test Co",
                                "sector": "Industrials",
                                "listed_date": date(2020, 1, 1),
                                "is_synthetic": True,
                            }
                        ],
                    )
                    from backend.app.database.models.instrument import Instrument

                    inst = session.execute(
                        select(Instrument).where(Instrument.isin == "IN9120P01011")
                    ).scalar_one()

                    # Raw MarketPrice remains completely immutable across adjustments
                    raw_df = _sample_prices()
                    ingest_ohlcv(session, inst.id, raw_df, source="synthetic_s12", is_synthetic=True)

                    ca_csv = (
                        "symbol,exchange,action_type,ex_date,record_date,ratio_numerator,ratio_denominator,cash_amount,notes\n"
                        "S12_TEST,NSE,SPLIT,2024-07-15,2024-07-15,2,1,,2-for-1 split\n"
                        "S12_TEST,NSE,BONUS,2024-08-20,2024-08-20,2,1,,1-for-1 bonus\n"
                        "S12_TEST,NSE,DIVIDEND,2024-11-18,2024-11-19,,,5.0,Dividend\n"
                    )
                    ca_batch = ingest_corporate_actions_csv_batch(
                        session,
                        ca_csv,
                        source="synthetic_s12",
                        is_synthetic=True,
                    )
                    assert ca_batch.duplicate_batch is False
                    assert ca_batch.rows_inserted == 3
                    assert ca_batch.provenance_tier == "synthetic"

                    # Exact duplicate batch is idempotent
                    ca_dup = ingest_corporate_actions_csv_batch(
                        session, ca_csv, source="synthetic_s12", is_synthetic=True
                    )
                    assert ca_dup.duplicate_batch is True

                    # Conflicting corporate action on same (instrument_id, action_type, ex_date) MUST reject
                    with pytest.raises(ValueError, match="Conflicting SPLIT"):
                        ingest_corporate_actions(
                            session,
                            [
                                {
                                    "instrument_id": inst.id,
                                    "action_type": "SPLIT",
                                    "ex_date": date(2024, 7, 15),
                                    "ratio_numerator": Decimal("5"),
                                    "ratio_denominator": Decimal("1"),
                                }
                            ],
                            source="synthetic_s12",
                            is_synthetic=True,
                        )

                    # Adjust DB prices strictly as of 2024-08-21 and check raw DB rows stay raw
                    db_prices = session.execute(
                        select(MarketPrice)
                        .where(MarketPrice.instrument_id == inst.id)
                        .order_by(MarketPrice.trading_date.asc())
                    ).scalars().all()
                    db_actions = session.execute(
                        select(CorporateAction)
                        .where(CorporateAction.instrument_id == inst.id)
                        .order_by(CorporateAction.ex_date.asc())
                    ).scalars().all()
                    px_df = pd.DataFrame(
                        [
                            {
                                "date": p.trading_date,
                                "open": p.open,
                                "high": p.high,
                                "low": p.low,
                                "close": p.close,
                                "volume": p.volume,
                                "is_synthetic": p.is_synthetic,
                                "source": p.source,
                            }
                            for p in db_prices
                        ]
                    )
                    adj = adjust_ohlcv_as_of(px_df, db_actions, evaluation_date=date(2024, 8, 21))
                    assert adj.loc[0, "close"] == pytest.approx(51.0)
                    session.refresh(db_prices[0])
                    assert db_prices[0].close == Decimal("204.0000")
                    assert db_prices[0].adjusted_close is None

                    # Market cap history derived from exact same-date DB close + historical shares
                    mcap_res = ingest_market_cap_history(
                        session,
                        inst.id,
                        [
                            {"trading_date": date(2024, 7, 12), "shares_outstanding": 1_000_000},
                            {"trading_date": date(2024, 7, 16), "shares_outstanding": 2_000_000},
                        ],
                        source="synthetic_s12",
                        is_synthetic=True,
                        derive_from_db_close=True,
                    )
                    assert mcap_res == {"inserted": 2, "skipped": 0}
                    assert get_market_cap_as_of(session, inst.id, date(2024, 7, 14), include_synthetic=False) is None
                    m_pit = get_market_cap_as_of(session, inst.id, date(2024, 7, 14), include_synthetic=True)
                    assert m_pit is not None
                    assert m_pit.market_cap_inr == Decimal("208000000.00")

                    # Fundamentals: non-overwriting revisions (annual FY2024 NULL quarter enforced) & standalone vs consolidated
                    fund_res = ingest_fundamentals(
                        session,
                        inst.id,
                        [
                            {
                                "fiscal_year": 2024,
                                "fiscal_quarter": None,
                                "filing_revision": 1,
                                "is_consolidated": True,
                                "is_restated": False,
                                "period_end_date": date(2024, 3, 31),
                                "published_at": datetime(2024, 5, 24, 15, 30, tzinfo=IST),
                                "revenue": Decimal("50000.00"),
                                "gross_profit": Decimal("21000.00"),
                                "operating_profit": Decimal("12000.00"),
                                "net_profit": Decimal("8000.00"),
                                "total_assets": Decimal("60000.00"),
                                "current_assets": Decimal("25000.00"),
                                "current_liabilities": Decimal("10000.00"),
                                "long_term_debt": Decimal("5000.00"),
                                "total_liabilities": Decimal("20000.00"),
                                "retained_earnings": Decimal("30000.00"),
                                "operating_cash_flow": Decimal("9500.00"),
                                "shares_outstanding": Decimal("1000000.00"),
                                "roe": Decimal("20.0000"),
                                "debt_to_equity": Decimal("0.0000"),  # genuine 0 preserved
                                "pe_ratio": Decimal("18.5000"),
                                "current_ratio": Decimal("2.5000"),
                            },
                            {
                                "fiscal_year": 2024,
                                "fiscal_quarter": None,
                                "filing_revision": 2,
                                "is_consolidated": True,
                                "is_restated": True,
                                "period_end_date": date(2024, 3, 31),
                                "published_at": datetime(2024, 8, 16, 11, 0, tzinfo=IST),
                                "revenue": Decimal("49500.00"),
                                "gross_profit": Decimal("20500.00"),
                                "operating_profit": Decimal("11200.00"),
                                "net_profit": Decimal("7400.00"),
                                "total_assets": Decimal("59500.00"),
                                "current_assets": Decimal("24000.00"),
                                "current_liabilities": Decimal("10000.00"),
                                "long_term_debt": Decimal("4500.00"),
                                "total_liabilities": Decimal("19500.00"),
                                "retained_earnings": Decimal("29400.00"),
                                "operating_cash_flow": Decimal("9100.00"),
                                "shares_outstanding": Decimal("1000000.00"),
                                "roe": Decimal("18.5000"),
                                "debt_to_equity": Decimal("0.0000"),
                                "pe_ratio": Decimal("19.8000"),
                                "current_ratio": Decimal("2.4000"),
                            },
                            {
                                "fiscal_year": 2024,
                                "fiscal_quarter": None,
                                "filing_revision": 1,
                                "is_consolidated": False,
                                "is_restated": False,
                                "period_end_date": date(2024, 3, 31),
                                "published_at": datetime(2024, 5, 24, 15, 30, tzinfo=IST),
                                "revenue": Decimal("38000.00"),
                                "net_profit": Decimal("6200.00"),
                                "roe": Decimal("16.0000"),
                                "pe_ratio": Decimal("20.0000"),
                            },
                        ],
                        source="synthetic_s12",
                        is_synthetic=True,
                    )
                    assert fund_res == {"inserted": 3, "skipped": 0}

                    # Canonical statement fields feed Altman Z'' cleanly without missing-proxy errors
                    sel_rev2, _ = get_point_in_time_fundamentals(
                        session,
                        inst.id,
                        date(2024, 8, 16),
                        consolidation_mode="consolidated",
                        include_synthetic=True,
                    )
                    assert len(sel_rev2) == 1 and sel_rev2[0].filing_revision == 2
                    z_val = altman_z_score(
                        {
                            "total_assets": float(sel_rev2[0].total_assets),
                            "current_assets": float(sel_rev2[0].current_assets),
                            "current_liabilities": float(sel_rev2[0].current_liabilities),
                            "retained_earnings": float(sel_rev2[0].retained_earnings),
                            "operating_profit": float(sel_rev2[0].operating_profit),
                            "total_liabilities": float(sel_rev2[0].total_liabilities),
                            "book_value": float(sel_rev2[0].total_assets - sel_rev2[0].total_liabilities),
                        },
                        sector="Industrials",
                    )
                    assert z_val is not None and z_val > 2.6

                    p_res = piotroski_f_score_detailed(
                        {
                            "net_profit": float(sel_rev2[0].net_profit),
                            "operating_cash_flow": float(sel_rev2[0].operating_cash_flow),
                            "total_assets": float(sel_rev2[0].total_assets),
                            "long_term_debt": float(sel_rev2[0].long_term_debt),
                            "current_ratio": float(sel_rev2[0].current_ratio),
                            "shares_outstanding": float(sel_rev2[0].shares_outstanding),
                            "gross_profit": float(sel_rev2[0].gross_profit),
                            "revenue": float(sel_rev2[0].revenue),
                        },
                        {
                            "net_profit": float(sel_rev2[0].net_profit) - 1000.0,
                            "total_assets": float(sel_rev2[0].total_assets) + 1000.0,
                            "long_term_debt": float(sel_rev2[0].long_term_debt) + 1000.0,
                            "current_ratio": 2.0,
                            "shares_outstanding": float(sel_rev2[0].shares_outstanding),
                            "gross_profit": 18000.0,
                            "revenue": 48000.0,
                        },
                    )
                    assert p_res.raw_score == 9 and p_res.proxies_used == {}

                    # Overwriting revision 1 directly MUST fail without touching rev=1
                    with pytest.raises(ValueError, match="conflicting values"):
                        ingest_fundamentals(
                            session,
                            inst.id,
                            [
                                {
                                    "fiscal_year": 2024,
                                    "fiscal_quarter": None,
                                    "filing_revision": 1,
                                    "is_consolidated": True,
                                    "is_restated": False,
                                    "period_end_date": date(2024, 3, 31),
                                    "published_at": datetime(2024, 5, 24, 15, 30, tzinfo=IST),
                                    "net_profit": Decimal("9999.00"),
                                    "roe": Decimal("25.0000"),
                                    "pe_ratio": Decimal("18.5000"),
                                }
                            ],
                            source="synthetic_s12",
                            is_synthetic=True,
                        )

                    # Verify DB NULLS NOT DISTINCT constraint rejects duplicate annual (fiscal_quarter=NULL) revision
                    sp_dup = session.begin_nested()
                    session.add(
                        Fundamental(
                            instrument_id=inst.id,
                            fiscal_year=2024,
                            fiscal_quarter=None,
                            filing_revision=1,
                            is_consolidated=True,
                            is_restated=False,
                            period_end_date=date(2024, 3, 31),
                        )
                    )
                    with pytest.raises(IntegrityError):
                        session.flush()
                    sp_dup.rollback()

                    # String bool trap & is_synthetic conflict must fail closed rather than skip
                    with pytest.raises(ValueError, match="must be a boolean"):
                        ingest_fundamentals(
                            session,
                            inst.id,
                            [
                                {
                                    "fiscal_year": 2025,
                                    "filing_revision": 1,
                                    "is_consolidated": "false",
                                    "period_end_date": date(2025, 3, 31),
                                    "published_at": datetime(2025, 5, 20, 10, 0, tzinfo=IST),
                                    "roe": Decimal("15.0"),
                                }
                            ],
                        )
                    with pytest.raises(ValueError, match="conflicting values"):
                        ingest_fundamentals(
                            session,
                            inst.id,
                            [
                                {
                                    "fiscal_year": 2024,
                                    "fiscal_quarter": None,
                                    "filing_revision": 1,
                                    "is_consolidated": True,
                                    "is_restated": False,
                                    "period_end_date": date(2024, 3, 31),
                                    "published_at": datetime(2024, 5, 24, 15, 30, tzinfo=IST),
                                    "revenue": Decimal("50000.00"),
                                    "gross_profit": Decimal("21000.00"),
                                    "operating_profit": Decimal("12000.00"),
                                    "net_profit": Decimal("8000.00"),
                                    "total_assets": Decimal("60000.00"),
                                    "current_assets": Decimal("25000.00"),
                                    "current_liabilities": Decimal("10000.00"),
                                    "long_term_debt": Decimal("5000.00"),
                                    "total_liabilities": Decimal("20000.00"),
                                    "retained_earnings": Decimal("30000.00"),
                                    "operating_cash_flow": Decimal("9500.00"),
                                    "shares_outstanding": Decimal("1000000.00"),
                                    "roe": Decimal("20.0000"),
                                    "debt_to_equity": Decimal("0.0000"),
                                    "pe_ratio": Decimal("18.5000"),
                                    "current_ratio": Decimal("2.5000"),
                                }
                            ],
                            source="real_override_attempt",
                            is_synthetic=False,
                        )
            finally:
                tx.rollback()

    def test_csv_batches_rejection_counts_atomic_rollback_and_offline_providers(self, pg_test_engine):
        assert settings.analysis_allow_provider_fallback is False
        assert settings.is_external_provider_permitted is False

        # Offline providers preserve provenance tiers cleanly
        synth = SyntheticResearchProvider(seed=7, include_sample_corporate_actions=True)
        assert synth.get_provider_info().has_fundamentals is True
        ca_synth = synth.get_corporate_actions("SYNTH_ALPHA", "NSE")
        assert len(ca_synth) == 2
        assert bool((ca_synth["is_synthetic"] == True).all())  # noqa: E712
        assert bool((ca_synth["is_official_feed"] == False).all())  # noqa: E712
        assert (ca_synth["source"] == SYNTHETIC_PROVIDER_SOURCE).all()

        f_synth = synth.get_point_in_time_fundamentals("SYNTH_ALPHA", "NSE", as_of=date(2024, 5, 20))
        assert len(f_synth) == 1
        assert bool(f_synth.iloc[0]["is_synthetic"]) is True

        m_synth = synth.get_historical_market_cap("SYNTH_ALPHA", "NSE", date(2024, 1, 2), date(2024, 1, 10))
        assert not m_synth.empty
        assert bool((m_synth["is_synthetic"] == True).all())  # noqa: E712

        # LocalCSVDataProvider stays local_unverified & offline
        local = LocalCSVDataProvider("bhavcopy_local")
        assert local.get_provider_info().has_fundamentals is False
        local.register_corporate_actions_csv(
            csv_text=(
                "symbol,exchange,action_type,ex_date,ratio_numerator,ratio_denominator,cash_amount,notes\n"
                "LOCALSym,NSE,DIVIDEND,2024-06-15,,,12.50,Final div\n"
            )
        )
        local_ca = local.get_corporate_actions("LOCALSYM", "NSE")
        assert len(local_ca) == 1
        assert local_ca.iloc[0]["provenance_tier"] == "local_unverified"
        assert bool(local_ca.iloc[0]["is_official_feed"]) is False

        # CSV parser tests for corporate actions, market_cap & fundamentals
        ca_parsed = parse_corporate_actions_csv(
            "symbol,exchange,action_type,ex_date,ratio_numerator,ratio_denominator,cash_amount,notes\n"
            "TESTCO,NSE,SPLIT,2024-07-15,2,1,,2-for-1\n"
            "TESTCO,NSE,DIVIDEND,2024-08-01,,,0,Zero div\n"
        )
        assert len(ca_parsed.valid_rows) == 1 and any("Row 2:" in e for e in ca_parsed.errors)
        mc_parsed = parse_market_cap_csv("trading_date,shares_outstanding,close_price\n2024-05-02,1000,50.5\n")
        assert not mc_parsed.errors and mc_parsed.valid_rows[0]["shares_outstanding"] == 1000
        f_parsed = parse_fundamentals_csv(
            "fiscal_year,period_end_date,published_at,revenue,debt_to_equity\n"
            "2024,2024-03-31,2024-05-20T10:00:00+05:30,10000,0\n"
        )
        assert not f_parsed.errors and f_parsed.valid_rows[0]["debt_to_equity"] == Decimal("0.0000")

        with pg_test_engine.connect() as conn:
            tx = conn.begin()
            try:
                with Session(bind=conn) as session:
                    ingest_instruments(
                        session,
                        [
                            {
                                "symbol": "BATCH_S12",
                                "exchange": Exchange.NSE,
                                "isin": "IN9120P01029",
                                "company_name": "Batch Test Co",
                                "is_synthetic": False,
                            }
                        ],
                    )
                    from backend.app.database.models.instrument import Instrument

                    inst = session.execute(
                        select(Instrument).where(Instrument.isin == "IN9120P01029")
                    ).scalar_one()

                    # Partial batch with fail_on_row_error=False records exact rejection counts
                    mixed_ca_csv = (
                        "symbol,exchange,action_type,ex_date,ratio_numerator,ratio_denominator,cash_amount,notes\n"
                        "BATCH_S12,NSE,DIVIDEND,2024-09-10,,,4.25,Interim\n"
                        "BATCH_S12,NSE,SPLIT,2024-10-01,,,,Missing ratios\n"
                    )
                    outcome = ingest_corporate_actions_csv_batch(
                        session,
                        mixed_ca_csv,
                        source="local_csv_test",
                        is_synthetic=False,
                        fail_on_row_error=False,
                    )
                    assert outcome.rows_total == 2
                    assert outcome.rows_inserted == 1
                    assert outcome.rows_rejected == 1

                    # Failed batch with fail_on_row_error=True rolls back cleanly inside savepoint
                    sp = session.begin_nested()
                    with pytest.raises(ValueError):
                        ingest_market_cap_csv_batch(
                            session,
                            inst.id,
                            "trading_date,shares_outstanding,market_cap_inr\n2024-09-10,-10,1000\n",
                            source="local_csv_bad",
                        )
                    sp.rollback()
                    assert (
                        session.execute(
                            select(MarketCapHistory).where(MarketCapHistory.instrument_id == inst.id)
                        ).scalar_one_or_none()
                        is None
                    )
                    assert (
                        session.execute(
                            select(IngestionBatch).where(IngestionBatch.source == "local_csv_bad")
                        ).scalar_one_or_none()
                        is None
                    )

                    # Atomic fundamentals batch with rev1 + rev2
                    f_csv = (
                        "fiscal_year,fiscal_quarter,filing_revision,is_consolidated,is_restated,period_end_date,published_at,revenue,net_profit,roe,pe_ratio\n"
                        "2024,1,1,true,false,2024-06-30,2024-08-01T14:00:00+05:30,10000,1200,14.5,20.0\n"
                        "2024,1,2,true,true,2024-06-30,2024-09-02T14:00:00+05:30,9800,1150,14.0,21.0\n"
                    )
                    f_batch = ingest_fundamentals_csv_batch(
                        session, inst.id, f_csv, source="local_csv_fund"
                    )
                    assert f_batch.rows_inserted == 2
            finally:
                tx.rollback()


class TestCorporateActionsAPI:
    @pytest.mark.asyncio
    async def test_corporate_actions_endpoint_auth_provenance_and_error_handling(self, pg_test_engine):
        async_url = _get_test_db_async_url()
        if async_url is None:
            pytest.skip("TEST_DATABASE_URL not configured")

        engine = create_async_engine(async_url, future=True)
        try:
            async with engine.connect() as conn:
                outer_tx = await conn.begin()
                session_maker = async_sessionmaker(
                    conn,
                    class_=AsyncSession,
                    expire_on_commit=False,
                    join_transaction_mode="create_savepoint",
                )

                async def override_get_db():
                    async with session_maker() as s:
                        yield s

                try:
                    async with session_maker() as seed_s:
                        user = User(
                            email="s12_api_user@stockpile.com",
                            password_hash=hash_password("Stage12_StrongPass!"),
                            is_active=True,
                        )
                        seed_s.add(user)
                        await seed_s.flush()
                        await seed_s.run_sync(
                            lambda sync_s: ingest_instruments(
                                sync_s,
                                [
                                    {
                                        "symbol": "API_CA_SYM",
                                        "exchange": Exchange.NSE,
                                        "isin": "IN9120P01037",
                                        "company_name": "API Corporate Actions Co",
                                        "is_synthetic": False,
                                    }
                                ],
                            )
                        )
                        await seed_s.run_sync(
                            lambda sync_s: ingest_corporate_actions_csv_batch(
                                sync_s,
                                (
                                    "symbol,exchange,action_type,ex_date,ratio_numerator,ratio_denominator,cash_amount,notes\n"
                                    "API_CA_SYM,NSE,SPLIT,2024-07-15,2,1,,Split\n"
                                    "API_CA_SYM,NSE,DIVIDEND,2024-11-18,,,7.5,Interim Div\n"
                                ),
                                source="synthetic_api_s12",
                                is_synthetic=True,
                            )
                        )
                        await seed_s.commit()

                    app.dependency_overrides[get_db] = override_get_db
                    transport = ASGITransport(app=app)
                    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                        # 1) Unauthenticated & invalid token blocked
                        assert (await client.get("/api/v1/data/corporate-actions/API_CA_SYM")).status_code in (401, 403)
                        assert (
                            await client.get(
                                "/api/v1/data/corporate-actions/API_CA_SYM",
                                headers={"Authorization": "Bearer invalid-token"},
                            )
                        ).status_code == 401

                        login_r = await client.post(
                            "/api/v1/auth/login",
                            json={"email": "s12_api_user@stockpile.com", "password": "Stage12_StrongPass!"},
                        )
                        assert login_r.status_code == 200
                        headers = {"Authorization": f"Bearer {login_r.json()['access_token']}"}

                        # 2) Unregistered -> 404 (no external fallback!)
                        r_404 = await client.get("/api/v1/data/corporate-actions/NO_SUCH_CO", headers=headers)
                        assert r_404.status_code == 404

                        # 3) Synthetic hidden by default when include_synthetic=false
                        r_real = await client.get("/api/v1/data/corporate-actions/API_CA_SYM", headers=headers)
                        assert r_real.status_code == 200
                        assert r_real.json()["total"] == 0

                        # 4) Explicitly include_synthetic=true + filter action_type=DIVIDEND
                        r_synth = await client.get(
                            "/api/v1/data/corporate-actions/API_CA_SYM?include_synthetic=true&action_type=DIVIDEND",
                            headers=headers,
                        )
                        assert r_synth.status_code == 200
                        payload = r_synth.json()
                        assert payload["total"] == 1
                        assert payload["items"][0]["cash_amount"] == pytest.approx(7.5)
                        assert payload["items"][0]["is_synthetic"] is True
                        assert payload["items"][0]["is_official_feed"] is False
                        assert any("SYNTHETIC_DATA" in w for w in payload["warnings"])

                        # 4b) Pagination across multiple actions works accurately
                        r_page = await client.get(
                            "/api/v1/data/corporate-actions/API_CA_SYM?include_synthetic=true&limit=1&offset=1",
                            headers=headers,
                        )
                        assert r_page.status_code == 200
                        p_body = r_page.json()
                        assert p_body["total"] == 2 and p_body["limit"] == 1 and p_body["offset"] == 1
                        assert len(p_body["items"]) == 1 and p_body["items"][0]["action_type"] == "DIVIDEND"

                        # 5) Invalid date window -> 422
                        r_422 = await client.get(
                            "/api/v1/data/corporate-actions/API_CA_SYM?start_date=2025-01-10&end_date=2025-01-01",
                            headers=headers,
                        )
                        assert r_422.status_code == 422

                        # 6) New Stage 1.2 batch dataset_type works in /api/v1/data/batches
                        r_batches = await client.get(
                            "/api/v1/data/batches?dataset_type=corporate_actions&is_synthetic=true",
                            headers=headers,
                        )
                        assert r_batches.status_code == 200
                        assert r_batches.json()["total"] == 1
                finally:
                    app.dependency_overrides.clear()
                    await outer_tx.rollback()
        finally:
            await engine.dispose()

    @pytest.mark.asyncio
    async def test_corporate_actions_db_error_masks_internal_details(self):
        async def fake_user():
            return User(email="mask@stockpile.local", password_hash="x", is_active=True)

        class BrokenDB:
            async def execute(self, *args, **kwargs):
                raise SQLAlchemyError("postgresql+asyncpg://secret@host/db details")

        async def broken_db():
            yield BrokenDB()

        from backend.app.core.dependencies import get_current_user

        app.dependency_overrides[get_current_user] = fake_user
        app.dependency_overrides[get_db] = broken_db
        try:
            transport = ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                r = await client.get("/api/v1/data/corporate-actions/INFY")
                assert r.status_code == 500
                assert r.json()["detail"] == "Internal database error"
                assert "secret" not in r.text
        finally:
            app.dependency_overrides.clear()

    @pytest.mark.asyncio
    async def test_analysis_service_pit_restatement_and_cutoff_selection(self, pg_test_engine):
        async_url = _get_test_db_async_url()
        if async_url is None:
            pytest.skip("TEST_DATABASE_URL not configured")

        engine = create_async_engine(async_url, future=True)
        try:
            async with engine.connect() as conn:
                outer_tx = await conn.begin()
                session_maker = async_sessionmaker(
                    conn,
                    class_=AsyncSession,
                    expire_on_commit=False,
                    join_transaction_mode="create_savepoint",
                )
                try:
                    async with session_maker() as seed_s:
                        await seed_s.run_sync(
                            lambda sync_s: ingest_instruments(
                                sync_s,
                                [
                                    {
                                        "symbol": "AS_PIT_SYM",
                                        "exchange": Exchange.NSE,
                                        "isin": "IN9120P01045",
                                        "company_name": "Analysis PIT Test Co",
                                        "is_synthetic": True,
                                    }
                                ],
                            )
                        )
                        from backend.app.database.models.instrument import Instrument

                        inst_id = (
                            await seed_s.execute(
                                select(Instrument.id).where(Instrument.isin == "IN9120P01045")
                            )
                        ).scalar_one()
                        await seed_s.run_sync(
                            lambda sync_s: ingest_fundamentals(
                                sync_s,
                                inst_id,
                                [
                                    {
                                        "fiscal_year": 2024,
                                        "fiscal_quarter": None,
                                        "filing_revision": 1,
                                        "is_consolidated": True,
                                        "is_restated": False,
                                        "period_end_date": date(2024, 3, 31),
                                        "published_at": datetime(2024, 5, 24, 15, 30, tzinfo=IST),
                                        "revenue": Decimal("40000.00"),
                                        "net_profit": Decimal("5000.00"),
                                        "roe": Decimal("18.0000"),
                                        "pe_ratio": Decimal("20.0000"),
                                    },
                                    {
                                        "fiscal_year": 2024,
                                        "fiscal_quarter": None,
                                        "filing_revision": 2,
                                        "is_consolidated": True,
                                        "is_restated": True,
                                        "period_end_date": date(2024, 3, 31),
                                        "published_at": datetime(2024, 8, 14, 16, 0, tzinfo=IST),
                                        "revenue": Decimal("39000.00"),
                                        "net_profit": Decimal("4400.00"),
                                        "roe": Decimal("16.5000"),
                                        "pe_ratio": Decimal("22.0000"),
                                    },
                                ],
                                source="synthetic_as_pit",
                                is_synthetic=True,
                            )
                        )
                        await seed_s.commit()

                    async with session_maker() as q_s:
                        svc = AnalysisService()
                        # Friday 2024-05-24 15:30 IST -> hidden on Friday, visible Monday 2024-05-27
                        assert await svc._load_db_fundamentals(q_s, inst_id, reference_date=date(2024, 5, 24)) == []
                        mon = await svc._load_db_fundamentals(q_s, inst_id, reference_date=date(2024, 5, 27))
                        assert len(mon) == 1 and mon[0]["filing_revision"] == 1 and mon[0]["net_profit"] == pytest.approx(5000.0)
                        # Before rev2 post-holiday session (2024-08-15 holiday) -> still rev1!
                        hol = await svc._load_db_fundamentals(q_s, inst_id, reference_date=date(2024, 8, 15))
                        assert len(hol) == 1 and hol[0]["filing_revision"] == 1
                        # On 2024-08-16 -> deduplicated rev2 ONLY + synthetic warning propagated!
                        fri, fri_warnings = await svc._load_db_fundamentals_with_warnings(
                            q_s, inst_id, reference_date=date(2024, 8, 16)
                        )
                        assert len(fri) == 1 and fri[0]["filing_revision"] == 2 and fri[0]["net_profit"] == pytest.approx(4400.0)
                        assert any("SYNTHETIC_FUNDAMENTAL_DATA" in w for w in fri_warnings)
                finally:
                    await outer_tx.rollback()
        finally:
            await engine.dispose()


class TestStage121DefensiveHardening:
    def test_adjuster_rejects_duplicates_conflicts_mixed_symbols_and_accepts_single_symbol(self):
        raw_df = _sample_prices()

        # Duplicate identical action in DataFrame fails closed
        dup_df = pd.DataFrame(
            [
                {
                    "action_type": "SPLIT",
                    "ex_date": date(2024, 7, 15),
                    "ratio_numerator": Decimal("2"),
                    "ratio_denominator": Decimal("1"),
                },
                {
                    "action_type": "SPLIT",
                    "ex_date": date(2024, 7, 15),
                    "ratio_numerator": Decimal("2"),
                    "ratio_denominator": Decimal("1"),
                },
            ]
        )
        with pytest.raises(ValueError, match="duplicate/conflicting"):
            adjust_ohlcv_as_of(raw_df, dup_df, evaluation_date=date(2024, 8, 21))

        # Conflicting ratio on same (action_type, ex_date) fails closed
        conflict_df = pd.DataFrame(
            [
                {
                    "action_type": "SPLIT",
                    "ex_date": date(2024, 7, 15),
                    "ratio_numerator": Decimal("2"),
                    "ratio_denominator": Decimal("1"),
                },
                {
                    "action_type": "SPLIT",
                    "ex_date": date(2024, 7, 15),
                    "ratio_numerator": Decimal("5"),
                    "ratio_denominator": Decimal("1"),
                },
            ]
        )
        with pytest.raises(ValueError, match="duplicate/conflicting"):
            adjust_ohlcv_as_of(raw_df, conflict_df, evaluation_date=date(2024, 8, 21))

        # Mixed symbols, mixed exchanges, inconsistent missing symbol, and price-symbol mismatch fail closed
        mixed_sym_df = pd.DataFrame(
            [
                {
                    "symbol": "INFY",
                    "action_type": "SPLIT",
                    "ex_date": date(2024, 7, 15),
                    "ratio_numerator": Decimal("2"),
                    "ratio_denominator": Decimal("1"),
                },
                {
                    "symbol": "TCS",
                    "action_type": "BONUS",
                    "ex_date": date(2024, 8, 20),
                    "ratio_numerator": Decimal("2"),
                    "ratio_denominator": Decimal("1"),
                },
            ]
        )
        with pytest.raises(ValueError, match="Mixed symbol"):
            adjust_ohlcv_as_of(raw_df, mixed_sym_df, evaluation_date=date(2024, 8, 21))

        mixed_exch_df = pd.DataFrame(
            [
                {
                    "symbol": "INFY",
                    "exchange": "NSE",
                    "action_type": "SPLIT",
                    "ex_date": date(2024, 7, 15),
                    "ratio_numerator": Decimal("2"),
                    "ratio_denominator": Decimal("1"),
                },
                {
                    "symbol": "INFY",
                    "exchange": "BSE",
                    "action_type": "BONUS",
                    "ex_date": date(2024, 8, 20),
                    "ratio_numerator": Decimal("2"),
                    "ratio_denominator": Decimal("1"),
                },
            ]
        )
        with pytest.raises(ValueError, match="Mixed exchange"):
            adjust_ohlcv_as_of(raw_df, mixed_exch_df, evaluation_date=date(2024, 8, 21))

        inconsistent_sym_df = pd.DataFrame(
            [
                {
                    "symbol": "INFY",
                    "action_type": "SPLIT",
                    "ex_date": date(2024, 7, 15),
                    "ratio_numerator": Decimal("2"),
                    "ratio_denominator": Decimal("1"),
                },
                {
                    "symbol": None,
                    "action_type": "BONUS",
                    "ex_date": date(2024, 8, 20),
                    "ratio_numerator": Decimal("2"),
                    "ratio_denominator": Decimal("1"),
                },
            ]
        )
        with pytest.raises(ValueError, match="Inconsistent actions_df"):
            adjust_ohlcv_as_of(raw_df, inconsistent_sym_df, evaluation_date=date(2024, 8, 21))

        # Valid consistent single-symbol DataFrame (case/whitespace normalized) succeeds identically
        single_px = raw_df.copy()
        single_px["symbol"] = "INFY"
        single_sym_actions = pd.DataFrame(
            [
                {
                    "symbol": "infy",
                    "exchange": "nse",
                    "action_type": "SPLIT",
                    "ex_date": date(2024, 7, 15),
                    "ratio_numerator": Decimal("2"),
                    "ratio_denominator": Decimal("1"),
                },
                {
                    "symbol": " INFY ",
                    "exchange": "NSE",
                    "action_type": "BONUS",
                    "ex_date": date(2024, 8, 20),
                    "ratio_numerator": Decimal("2"),
                    "ratio_denominator": Decimal("1"),
                },
            ]
        )
        adj_ok, meta_ok = adjust_ohlcv_as_of(
            single_px, single_sym_actions, evaluation_date=date(2024, 8, 21), return_metadata=True
        )
        assert meta_ok.actions_applied_count == 2
        assert adj_ok["close"].tolist() == pytest.approx([51.0, 52.0, 52.5, 53.0, 54.0, 55.0])

        # Symbol mismatch between prices_df and actions_df fails closed
        tcs_px = raw_df.copy()
        tcs_px["symbol"] = "TCS"
        with pytest.raises(ValueError, match="does not match prices_df"):
            adjust_ohlcv_as_of(tcs_px, single_sym_actions, evaluation_date=date(2024, 8, 21))

    def test_provenance_conflict_and_matching_reingestion(self, pg_test_engine):
        with pg_test_engine.connect() as conn:
            tx = conn.begin()
            try:
                with Session(bind=conn) as session:
                    ingest_instruments(
                        session,
                        [
                            {
                                "symbol": "PROV_S121",
                                "exchange": Exchange.NSE,
                                "isin": "IN9121P01019",
                                "company_name": "Provenance Guard Co",
                                "is_synthetic": False,
                            }
                        ],
                    )
                    from backend.app.database.models.instrument import Instrument

                    inst = session.execute(
                        select(Instrument).where(Instrument.isin == "IN9121P01019")
                    ).scalar_one()

                    split_rec = [
                        {
                            "instrument_id": inst.id,
                            "action_type": "SPLIT",
                            "ex_date": date(2024, 7, 15),
                            "ratio_numerator": Decimal("2"),
                            "ratio_denominator": Decimal("1"),
                            "notes": "2-for-1",
                        }
                    ]
                    assert ingest_corporate_actions(
                        session, split_rec, source="synth_ca", is_synthetic=True
                    ) == {"inserted": 1, "skipped": 0, "rejected": []}

                    # Matching provenance re-ingestion skips idempotently
                    assert ingest_corporate_actions(
                        session, split_rec, source="synth_ca_mirror", is_synthetic=True
                    ) == {"inserted": 0, "skipped": 1, "rejected": []}

                    # Synthetic -> unverified conflict raises explicit error (or rejects cleanly when fail_on_error=False)
                    with pytest.raises(ValueError, match="Provenance conflict"):
                        ingest_corporate_actions(
                            session, split_rec, source="csv_unverified", is_synthetic=False, is_official_feed=False
                        )
                    non_fatal = ingest_corporate_actions(
                        session,
                        split_rec,
                        source="csv_unverified",
                        is_synthetic=False,
                        is_official_feed=False,
                        fail_on_error=False,
                    )
                    assert non_fatal["skipped"] == 0 and len(non_fatal["rejected"]) == 1

                    # Synthetic -> official conflict raises explicit error
                    with pytest.raises(ValueError, match="Provenance conflict"):
                        ingest_corporate_actions(
                            session, split_rec, source="nse_official", is_synthetic=False, is_official_feed=True
                        )

                    # Unverified -> official conflict also raises explicit error
                    div_rec = [
                        {
                            "instrument_id": inst.id,
                            "action_type": "DIVIDEND",
                            "ex_date": date(2024, 9, 10),
                            "cash_amount": Decimal("5.0000"),
                        }
                    ]
                    assert ingest_corporate_actions(
                        session, div_rec, source="csv_div", is_synthetic=False, is_official_feed=False
                    )["inserted"] == 1
                    with pytest.raises(ValueError, match="Provenance conflict"):
                        ingest_corporate_actions(
                            session, div_rec, source="nse_div", is_synthetic=False, is_official_feed=True
                        )

                    # MarketCapHistory: matching provenance skips; synthetic-to-unverified & synthetic-to-official fail
                    mcap_rec = [
                        {
                            "trading_date": date(2024, 7, 12),
                            "shares_outstanding": 1_000_000,
                            "market_cap_inr": Decimal("208000000.00"),
                        }
                    ]
                    assert ingest_market_cap_history(
                        session, inst.id, mcap_rec, source="synth_mc", is_synthetic=True
                    ) == {"inserted": 1, "skipped": 0}
                    assert ingest_market_cap_history(
                        session, inst.id, mcap_rec, source="synth_mc_mirror", is_synthetic=True
                    ) == {"inserted": 0, "skipped": 1}

                    with pytest.raises(ValueError, match="Provenance conflict"):
                        ingest_market_cap_history(
                            session, inst.id, mcap_rec, source="csv_mc", is_synthetic=False, is_official_feed=False
                        )
                    with pytest.raises(ValueError, match="Provenance conflict"):
                        ingest_market_cap_history(
                            session, inst.id, mcap_rec, source="nse_mc", is_synthetic=False, is_official_feed=True
                        )
            finally:
                tx.rollback()

    @pytest.mark.asyncio
    async def test_quant_universe_pit_warning_propagation_and_default_exclusion(self, pg_test_engine):
        async_url = _get_test_db_async_url()
        if async_url is None:
            pytest.skip("TEST_DATABASE_URL not configured")

        engine = create_async_engine(async_url, future=True)
        try:
            async with engine.connect() as conn:
                outer_tx = await conn.begin()
                session_maker = async_sessionmaker(
                    conn,
                    class_=AsyncSession,
                    expire_on_commit=False,
                    join_transaction_mode="create_savepoint",
                )
                try:
                    async with session_maker() as seed_s:
                        await seed_s.run_sync(
                            lambda sync_s: ingest_instruments(
                                sync_s,
                                [
                                    {
                                        "symbol": "Q_TGT_S121",
                                        "exchange": Exchange.NSE,
                                        "isin": "IN9121P01027",
                                        "company_name": "Quant Target Real Co",
                                        "sector": "IT",
                                        "is_synthetic": False,
                                    },
                                    {
                                        "symbol": "Q_LEG_S121",
                                        "exchange": Exchange.NSE,
                                        "isin": "IN9121P01035",
                                        "company_name": "Quant Peer Legacy Co",
                                        "sector": "IT",
                                        "is_synthetic": False,
                                    },
                                    {
                                        "symbol": "Q_SYN_S121",
                                        "exchange": Exchange.NSE,
                                        "isin": "IN9121P01043",
                                        "company_name": "Quant Peer Synthetic Co",
                                        "sector": "IT",
                                        "is_synthetic": True,
                                    },
                                ],
                            )
                        )
                        from backend.app.database.models.instrument import Instrument

                        inst_rows = (
                            await seed_s.execute(
                                select(Instrument).where(
                                    Instrument.isin.in_(["IN9121P01027", "IN9121P01035", "IN9121P01043"])
                                )
                            )
                        ).scalars().all()
                        by_isin = {r.isin: r.id for r in inst_rows}
                        tgt_id = by_isin["IN9121P01027"]
                        leg_id = by_isin["IN9121P01035"]
                        syn_id = by_isin["IN9121P01043"]

                        # Seed 55 clean trading bars + DailyReturns ending 2024-08-21
                        trading_days = [
                            d.date() for d in pd.bdate_range(end=date(2024, 8, 21), periods=55)
                        ]
                        for idx_d, td in enumerate(trading_days):
                            base_px = Decimal("100.0000") + Decimal(idx_d)
                            for iid in (tgt_id, leg_id, syn_id):
                                seed_s.add(
                                    MarketPrice(
                                        instrument_id=iid,
                                        trading_date=td,
                                        open=base_px - Decimal("1"),
                                        high=base_px + Decimal("2"),
                                        low=base_px - Decimal("2"),
                                        close=base_px,
                                        volume=25_000,
                                        source="local_csv_test",
                                        is_synthetic=(iid == syn_id),
                                        retrieved_at=datetime.now(UTC),
                                    )
                                )
                                seed_s.add(
                                    DailyReturn(
                                        instrument_id=iid,
                                        date=td,
                                        return_1d=0.002 + (0.0005 * (idx_d % 3)),
                                        return_20d=0.05 if iid == tgt_id else 0.03,
                                    )
                                )

                        # Target has CLEAN real published_at fundamentals (no target PIT warnings)
                        seed_s.add(
                            Fundamental(
                                instrument_id=tgt_id,
                                fiscal_year=2024,
                                fiscal_quarter=None,
                                filing_revision=1,
                                is_consolidated=True,
                                is_restated=False,
                                is_synthetic=False,
                                period_end_date=date(2024, 3, 31),
                                published_at=datetime(2024, 5, 20, 10, 0, tzinfo=IST),
                                revenue=Decimal("50000.00"),
                                net_profit=Decimal("7000.00"),
                                roe=Decimal("20.0000"),
                                roce=Decimal("24.0000"),
                                pe_ratio=Decimal("18.0000"),
                                pb_ratio=Decimal("3.0000"),
                                operating_margin=Decimal("22.0000"),
                                free_cash_flow=Decimal("5000.00"),
                                source="local_csv_test",
                                retrieved_at=datetime.now(UTC),
                            )
                        )
                        # Peer 1 has legacy unpublished row (published_at=None)
                        seed_s.add(
                            Fundamental(
                                instrument_id=leg_id,
                                fiscal_year=2024,
                                fiscal_quarter=None,
                                filing_revision=1,
                                is_consolidated=True,
                                is_restated=False,
                                is_synthetic=False,
                                period_end_date=date(2024, 3, 31),
                                published_at=None,
                                revenue=Decimal("30000.00"),
                                net_profit=Decimal("3000.00"),
                                roe=Decimal("14.0000"),
                                roce=Decimal("16.0000"),
                                pe_ratio=Decimal("24.0000"),
                                pb_ratio=Decimal("4.5000"),
                                operating_margin=Decimal("15.0000"),
                                free_cash_flow=Decimal("2000.00"),
                                source="legacy_import",
                                retrieved_at=datetime.now(UTC),
                            )
                        )
                        # Peer 2 has synthetic fundamental fixture (is_synthetic=True)
                        seed_s.add(
                            Fundamental(
                                instrument_id=syn_id,
                                fiscal_year=2024,
                                fiscal_quarter=None,
                                filing_revision=1,
                                is_consolidated=True,
                                is_restated=False,
                                is_synthetic=True,
                                period_end_date=date(2024, 3, 31),
                                published_at=datetime(2024, 5, 22, 10, 0, tzinfo=IST),
                                revenue=Decimal("25000.00"),
                                net_profit=Decimal("2500.00"),
                                roe=Decimal("12.0000"),
                                roce=Decimal("14.0000"),
                                pe_ratio=Decimal("26.0000"),
                                pb_ratio=Decimal("5.0000"),
                                operating_margin=Decimal("13.0000"),
                                free_cash_flow=Decimal("1500.00"),
                                source="synthetic_peer",
                                retrieved_at=datetime.now(UTC),
                            )
                        )
                        await seed_s.commit()

                    async with session_maker() as q_s:
                        svc = AnalysisService()
                        ref_d = date(2024, 8, 21)

                        # 1) Direct target fundamentals have zero PIT/synthetic warnings
                        _, tgt_warnings = await svc._load_db_fundamentals_with_warnings(
                            q_s, tgt_id, reference_date=ref_d
                        )
                        assert tgt_warnings == []

                        # 2) Strict default-exclusion mode excludes both legacy & synthetic filings cleanly
                        all_fund_rows = (
                            await q_s.execute(
                                select(Fundamental).where(Fundamental.instrument_id.in_([tgt_id, leg_id, syn_id]))
                            )
                        ).scalars().all()
                        default_pit, default_warn = select_point_in_time_fundamentals(all_fund_rows, ref_d)
                        assert {r.instrument_id for r in default_pit} == {tgt_id}
                        assert any("NULL published_at" in w for w in default_warn)

                        strict_df, strict_warn = await svc._load_db_quant_universe_with_warnings(
                            q_s,
                            tgt_id,
                            reference_date=ref_d,
                            include_synthetic=False,
                            allow_legacy_without_published_at=False,
                        )
                        assert pd.isna(strict_df.loc[syn_id, "roe"])
                        assert pd.isna(strict_df.loc[leg_id, "roe"])
                        assert not any("SYNTHETIC_FUNDAMENTAL_DATA" in w for w in strict_warn)
                        assert not any("NON_PIT_LEGACY_ROW" in w for w in strict_warn)
                        assert any("NULL published_at" in w for w in strict_warn)

                        # 3) Full analysis propagates BOTH peer warnings cleanly into bundle & persisted StockAnalysis
                        bundle = await svc.analyze_and_persist(
                            q_s, "Q_TGT_S121", "NSE", reference_date=ref_d
                        )
                        assert bundle.scores["quality_score"] is not None
                        assert any("NON_PIT_LEGACY_ROW" in w for w in bundle.warnings)
                        assert any("SYNTHETIC_FUNDAMENTAL_DATA" in w for w in bundle.warnings)

                        resp_payload = bundle_to_response_dict(bundle)
                        assert any("NON_PIT_LEGACY_ROW" in w for w in resp_payload["warnings"])
                        assert any("SYNTHETIC_FUNDAMENTAL_DATA" in w for w in resp_payload["warnings"])

                        persisted = await svc.get_persisted_analysis(
                            q_s, "Q_TGT_S121", "NSE", analysis_date=ref_d
                        )
                        assert persisted is not None
                        assert any("NON_PIT_LEGACY_ROW" in w for w in persisted.warnings)
                        assert any("SYNTHETIC_FUNDAMENTAL_DATA" in w for w in persisted.warnings)

                        # Scoring unchanged relative to running with same DataFrame without quant warnings
                        qu_df, qu_warn = await svc._load_db_quant_universe_with_warnings(
                            q_s, tgt_id, reference_date=ref_d
                        )
                        assert len(qu_df) >= 3 and len(qu_warn) >= 2
                        assert bundle.scores["quality_score"] == pytest.approx(
                            svc.run_engines(
                                symbol="Q_TGT_S121",
                                exchange="NSE",
                                price_df=await svc._load_db_prices(q_s, tgt_id, reference_date=ref_d),
                                financials=await svc._load_db_fundamentals(q_s, tgt_id, reference_date=ref_d),
                                quant_universe=qu_df,
                                instrument_id=tgt_id,
                                reference_date=ref_d,
                            ).scores["quality_score"]
                        )

                        # 4) reference_date=None branch also propagates peer warnings when used
                        _, no_ref_warn = await svc._load_db_quant_universe_with_warnings(
                            q_s, tgt_id, reference_date=None
                        )
                        assert any("NON_PIT_LEGACY_ROW" in w for w in no_ref_warn)
                        assert any("SYNTHETIC_FUNDAMENTAL_DATA" in w for w in no_ref_warn)
                finally:
                    await outer_tx.rollback()
        finally:
            await engine.dispose()
