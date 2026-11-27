"""
StockPile — Stage 0.2 Database & Ingestion Integrity Tests

Deterministic unit and PostgreSQL integration tests covering ORM schema parity,
ISIN & OHLCV validation, provenance enforcement, adjusted-close preservation,
multi-horizon DailyReturn math, idempotent reruns, and transaction rollback.
"""
from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pandas as pd
import pytest
from dotenv import dotenv_values
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from backend.app.data.ingestion.index_loader import ingest_index_ohlcv
from backend.app.data.ingestion.instrument_loader import (
    classify_market_cap,
    ingest_instruments,
    is_valid_isin,
    normalize_isin,
    parse_nse_equity_csv,
)
from backend.app.data.ingestion.price_loader import compute_daily_returns, ingest_ohlcv
from backend.app.data.validation.validators import OHLCVValidator
from backend.app.database.models.analysis import Decision
from backend.app.database.models.instrument import (
    Exchange,
    ExchangeListing,
    Instrument,
    MarketCapCategory,
)
from backend.app.database.models.market_data import DailyReturn, MarketIndex, MarketPrice


def _get_test_db_sync_url() -> str | None:
    """Resolve sync psycopg2 URL for stockpile_test_db without logging secrets."""
    raw = os.environ.get("TEST_DATABASE_URL") or dotenv_values(".env").get("TEST_DATABASE_URL")
    if not raw:
        return None
    url = make_url(raw).set(drivername="postgresql+psycopg2").render_as_string(hide_password=False)
    if "stockpile_test_db" not in url:
        raise RuntimeError("Refusing to run DB integration tests against non-test database")
    return url


@pytest.fixture(scope="module")
def pg_test_engine():
    """Module-scoped engine connected strictly to stockpile_test_db."""
    url = _get_test_db_sync_url()
    if url is None:
        pytest.skip("TEST_DATABASE_URL not configured")
    engine = create_engine(url, future=True)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def db_session(pg_test_engine):
    """Provide an isolated SQLAlchemy Session rolled back after each test."""
    conn = pg_test_engine.connect()
    outer_tx = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        if outer_tx.is_active:
            outer_tx.rollback()
        conn.close()


# ═══════════════════════════════════════════════════════════════════
# Unit Tests: Identifiers, Market Cap Classification, CSV & Validator
# ═══════════════════════════════════════════════════════════════════


class TestIdentifiersAndClassification:
    def test_isin_validation_accepts_valid_and_rejects_invalid(self):
        assert normalize_isin("ine002a01018") == "INE002A01018"
        assert is_valid_isin("INE467B01029") is True
        assert is_valid_isin("US0378331005") is True

        for bad in (
            None,
            "",
            "   ",
            "INE-RELIANCE",
            "NSE-TCS",
            "INE002A0101",     # 11 chars
            "INE002A010189",   # 13 chars
            "12E002A01018",    # starts with digits
            "INE002A0101A",    # non-digit check char
        ):
            assert normalize_isin(bad) is None
            assert is_valid_isin(bad) is False

    def test_classify_market_cap_preserves_none_and_enum_names(self):
        assert classify_market_cap(None) is None
        assert classify_market_cap(0) is None
        assert classify_market_cap(-100) is None
        assert classify_market_cap(25_000) == MarketCapCategory.LARGE
        assert classify_market_cap(10_000) == MarketCapCategory.MID
        assert classify_market_cap(2_500) == MarketCapCategory.SMALL
        assert classify_market_cap(500) == MarketCapCategory.MICRO

    def test_parse_nse_equity_csv_preserves_non_eq_series(self):
        csv_text = (
            "SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, "
            "MARKET LOT, ISIN NUMBER, FACE VALUE\n"
            "SYNTHREL,Synthetic Reliance Ltd, EQ, 01-JAN-2020, 10, 1, INE002A01018, 10\n"
            "SYNTHBE,Synthetic Surveillance Ltd, BE, 01-JAN-2020, 10, 1, INE999A01011, 10\n"
            "SYNTHBAD,Missing ISIN Corp, SM, 01-JAN-2020, 10, 1, , 10\n"
        )
        records = parse_nse_equity_csv(csv_text)
        assert len(records) == 3
        assert records[0]["segment"] == "EQ"
        assert records[1]["segment"] == "BE"
        assert records[2]["segment"] == "SM"
        assert records[2]["isin"] == ""


class TestOHLCVValidatorHardening:
    @staticmethod
    def _base_df(rows: int = 3) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "date": pd.date_range("2025-01-01", periods=rows, freq="B"),
                "open": [100.0 + i for i in range(rows)],
                "high": [105.0 + i for i in range(rows)],
                "low": [98.0 + i for i in range(rows)],
                "close": [103.0 + i for i in range(rows)],
                "volume": [10_000 + i * 100 for i in range(rows)],
            }
        )

    def test_rejects_zero_and_negative_prices(self):
        df = self._base_df()
        df.loc[1, "close"] = 0.0
        res = OHLCVValidator().validate(df)
        assert res.valid is False
        assert type(res.records_invalid) is int
        assert type(res.records_valid) is int
        assert res.records_invalid == 1

        df_neg = self._base_df()
        df_neg.loc[0, "low"] = -5.0
        res_neg = OHLCVValidator().validate(df_neg)
        assert res_neg.valid is False
        assert any("below" in e for e in res_neg.errors)

    def test_rejects_ohlc_range_violation_and_nulls(self):
        df_range = self._base_df()
        df_range.loc[1, "high"] = 100.0  # < close (104.0) while >= low (99.0)
        res_range = OHLCVValidator().validate(df_range)
        assert res_range.valid is False
        assert any("OHLC range violations" in e for e in res_range.errors)

        df_null = self._base_df()
        df_null.loc[2, "close"] = None
        res_null = OHLCVValidator().validate(df_null)
        assert res_null.valid is False
        assert any("null values" in e for e in res_null.errors)

    def test_allows_nullable_volume_for_indices(self):
        df = self._base_df().drop(columns=["volume"])
        res_strict = OHLCVValidator().validate(df, require_volume=True)
        assert res_strict.valid is False

        res_index = OHLCVValidator().validate(df, require_volume=False)
        assert res_index.valid is True


# ═══════════════════════════════════════════════════════════════════
# PostgreSQL Integration Tests (stockpile_test_db)
# ═══════════════════════════════════════════════════════════════════


class TestDatabaseSchemaAndIngestion:
    def test_schema_tables_enums_and_columns(self, pg_test_engine):
        insp = inspect(pg_test_engine)
        tables = set(insp.get_table_names(schema="public"))
        expected_domain_tables = {
            "audit_logs",
            "backtest_runs",
            "backtest_trades",
            "daily_returns",
            "exchange_listings",
            "fundamentals",
            "holdings",
            "instruments",
            "market_indices",
            "market_prices",
            "ml_predictions",
            "model_registry",
            "news_events",
            "paper_orders",
            "portfolio_snapshots",
            "portfolios",
            "quarterly_results",
            "stock_analyses",
            "technical_signals",
            "trade_proposals",
            "trades",
            "users",
            "watchlist_items",
            "watchlists",
        }
        assert expected_domain_tables.issubset(tables)
        assert Decision.STRONG_BUY.value == "STRONG_BUY"
        assert Decision.INSUFFICIENT_EVIDENCE.value == "INSUFFICIENT_EVIDENCE"

        trade_cols = {c["name"] for c in insp.get_columns("trades")}
        assert "sebi_fee" in trade_cols

        index_cols = {c["name"]: c for c in insp.get_columns("market_indices")}
        assert {"source", "retrieved_at"}.issubset(index_cols.keys())
        assert index_cols["retrieved_at"]["type"].timezone is True

    def test_ingest_instruments_multi_series_and_idempotency(self, db_session):
        records = [
            {
                "symbol": "SYNTH1",
                "exchange": Exchange.NSE,
                "isin": "INE001A01018",
                "company_name": "Synthetic One Ltd",
                "sector": "IT",
                "mcap_cr": 25_000,
                "segment": "EQ",
            },
            {
                "symbol": "SYNTH2",
                "exchange": Exchange.NSE,
                "isin": "INE002B01015",
                "company_name": "Synthetic Two Ltd",
                "sector": "Industrials",
                "segment": "BE",
            },
            {
                "symbol": "500999",
                "exchange": Exchange.BSE,
                "isin": "INE001A01018",  # Dual listing on BSE
                "company_name": "Synthetic One Ltd",
                "segment": "A",
            },
            {
                "symbol": "BADISIN1",
                "exchange": Exchange.NSE,
                "isin": "INE-BADISIN1",
                "company_name": "Should Reject Fabricated",
            },
            {
                "symbol": "BADISIN2",
                "exchange": Exchange.NSE,
                "isin": None,
                "company_name": "Should Reject Missing",
            },
        ]

        res = ingest_instruments(db_session, records)
        assert res["created_instruments"] == 2
        assert res["created_listings"] == 3
        assert len(res["rejected"]) == 2

        inst1 = db_session.query(Instrument).filter_by(isin="INE001A01018").one()
        inst2 = db_session.query(Instrument).filter_by(isin="INE002B01015").one()
        assert inst1.market_cap_category == MarketCapCategory.LARGE
        assert inst2.market_cap_category is None  # missing mcap preserved as None

        be_listing = db_session.query(ExchangeListing).filter_by(symbol="SYNTH2").one()
        assert be_listing.segment == "BE"
        bse_listing = db_session.query(ExchangeListing).filter_by(symbol="500999").one()
        assert bse_listing.instrument_id == inst1.id
        assert bse_listing.is_primary is False

        # Ensure zero fabricated ISINs stored
        assert db_session.query(Instrument).filter(Instrument.isin.like("INE-%")).count() == 0

        # Idempotent rerun
        rerun = ingest_instruments(db_session, records[:3])
        assert rerun["created_instruments"] == 0
        assert rerun["created_listings"] == 0
        assert rerun["skipped"] == 3

        # Symbol conflict against different ISIN rejected
        conflict = ingest_instruments(
            db_session,
            [{"symbol": "SYNTH1", "exchange": Exchange.NSE, "isin": "INE999C01019"}],
        )
        assert len(conflict["rejected"]) == 1

    def test_ingest_ohlcv_provenance_adj_close_and_daily_returns(self, db_session):
        ingest_instruments(
            db_session,
            [
                {
                    "symbol": "SYNTHPX1",
                    "exchange": Exchange.NSE,
                    "isin": "INE111A01011",
                    "company_name": "Synthetic Price Unadj Ltd",
                    "segment": "EQ",
                },
                {
                    "symbol": "SYNTHPX2",
                    "exchange": Exchange.NSE,
                    "isin": "INE112A01019",
                    "company_name": "Synthetic Price Adj Ltd",
                    "segment": "EQ",
                },
            ],
        )
        inst1 = db_session.query(Instrument).filter_by(isin="INE111A01011").one()
        inst2 = db_session.query(Instrument).filter_by(isin="INE112A01019").one()

        start = date(2025, 1, 1)
        dates = [start + timedelta(days=i) for i in range(25)]
        closes = [100.0 * (1.01 ** i) for i in range(25)]
        df_no_adj = pd.DataFrame(
            {
                "date": dates,
                "open": [c * 0.995 for c in closes],
                "high": [c * 1.01 for c in closes],
                "low": [c * 0.99 for c in closes],
                "close": closes,
                "volume": [10_000 + i * 10 for i in range(25)],
            }
        )
        ts = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
        out1 = ingest_ohlcv(db_session, inst1.id, df_no_adj, source="synthetic_bhav", retrieved_at=ts)
        assert out1 == {"inserted": 25, "skipped": 0, "daily_returns_written": 24}

        stored_prices = (
            db_session.query(MarketPrice)
            .filter_by(instrument_id=inst1.id)
            .order_by(MarketPrice.trading_date.asc())
            .all()
        )
        assert len(stored_prices) == 25
        assert stored_prices[0].adjusted_close is None  # never copied from close
        assert stored_prices[0].source == "synthetic_bhav"
        assert stored_prices[0].retrieved_at == ts
        assert isinstance(stored_prices[0].close, Decimal)

        # Verify DailyReturn horizon calculations
        rets = (
            db_session.query(DailyReturn)
            .filter_by(instrument_id=inst1.id)
            .order_by(DailyReturn.date.asc())
            .all()
        )
        assert len(rets) == 24
        assert rets[0].date == dates[1]
        assert float(rets[0].return_1d) == pytest.approx(0.01, rel=1e-4)
        assert rets[0].return_5d is None
        assert rets[3].return_5d is None  # idx 4 -> only 4 prior days
        assert float(rets[4].return_5d) == pytest.approx((1.01 ** 5) - 1.0, rel=1e-4)
        assert rets[18].return_20d is None
        assert float(rets[19].return_20d) == pytest.approx((1.01 ** 20) - 1.0, rel=1e-4)
        assert all(r.return_60d is None for r in rets)

        # Case B: explicit adjusted_close distinct from unadjusted close
        df_adj = df_no_adj.iloc[:3].copy()
        df_adj["adjusted_close"] = [c * 0.5 for c in df_adj["close"]]
        ingest_ohlcv(db_session, inst2.id, df_adj, source="synthetic_yf", retrieved_at=ts)
        px2 = (
            db_session.query(MarketPrice)
            .filter_by(instrument_id=inst2.id)
            .order_by(MarketPrice.trading_date.asc())
            .first()
        )
        assert px2 is not None
        assert float(px2.close) == pytest.approx(100.0, rel=1e-4)
        assert float(px2.adjusted_close) == pytest.approx(50.0, rel=1e-4)

        # Idempotent rerun inserts 0 duplicates and recomputes Decimal closes cleanly
        out_rerun = ingest_ohlcv(db_session, inst1.id, df_no_adj, source="synthetic_bhav", retrieved_at=ts)
        assert out_rerun["inserted"] == 0
        assert out_rerun["skipped"] == 25
        assert compute_daily_returns(db_session, inst1.id) == 24

    def test_ingest_ohlcv_rejects_corrupt_data_and_missing_provenance(self, db_session):
        ingest_instruments(
            db_session,
            [{"symbol": "SYNTHBAD", "exchange": Exchange.NSE, "isin": "INE113A01017", "segment": "EQ"}],
        )
        inst = db_session.query(Instrument).filter_by(isin="INE113A01017").one()

        bad_df = pd.DataFrame(
            {
                "date": [date(2025, 2, 1), date(2025, 2, 2)],
                "open": [100.0, 100.0],
                "high": [102.0, 99.0],  # high < open and high < low
                "low": [98.0, 101.0],
                "close": [101.0, 100.0],
                "volume": [1000, 2000],
            }
        )
        with pytest.raises(ValueError, match="OHLCV validation failed"):
            ingest_ohlcv(db_session, inst.id, bad_df, source="synthetic")

        assert db_session.query(MarketPrice).filter_by(instrument_id=inst.id).count() == 0

        good_df = pd.DataFrame(
            {
                "date": [date(2025, 2, 1)],
                "open": [100.0],
                "high": [105.0],
                "low": [98.0],
                "close": [102.0],
                "volume": [1000],
            }
        )
        with pytest.raises(ValueError, match="source provenance"):
            ingest_ohlcv(db_session, inst.id, good_df, source="")
        with pytest.raises(ValueError, match="timezone-aware"):
            ingest_ohlcv(
                db_session,
                inst.id,
                good_df,
                source="synthetic",
                retrieved_at=datetime(2026, 11, 28, 12, 0),
            )

    def test_ingest_index_ohlcv_nullable_volume_and_idempotency(self, db_session):
        ts = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
        df = pd.DataFrame(
            {
                "date": [date(2025, 3, 3), date(2025, 3, 4)],
                "open": [22000.0, 22100.0],
                "high": [22250.0, 22300.0],
                "low": [21950.0, 22050.0],
                "close": [22150.0, 22220.0],
                "volume": [None, 125_000],
            }
        )
        first = ingest_index_ohlcv(db_session, "SYNTH_NIFTY_50", df, source="nse_index", retrieved_at=ts)
        assert first == {"inserted": 2, "skipped": 0}

        rows = (
            db_session.query(MarketIndex)
            .filter_by(name="SYNTH_NIFTY_50")
            .order_by(MarketIndex.date.asc())
            .all()
        )
        assert len(rows) == 2
        assert rows[0].volume is None
        assert rows[1].volume == 125_000
        assert rows[0].source == "nse_index"
        assert rows[0].retrieved_at == ts

        second = ingest_index_ohlcv(db_session, "SYNTH_NIFTY_50", df, source="nse_index", retrieved_at=ts)
        assert second == {"inserted": 0, "skipped": 2}

    def test_transaction_rollback_atomicity(self, pg_test_engine):
        unique_isin = "INE987Z01099"
        unique_sym = "SYNTHROLLBACK"
        session = Session(bind=pg_test_engine)
        try:
            res = ingest_instruments(
                session,
                [{"symbol": unique_sym, "exchange": Exchange.NSE, "isin": unique_isin, "segment": "EQ"}],
                fail_on_error=True,
            )
            assert res["created_instruments"] == 1
            inst = session.query(Instrument).filter_by(isin=unique_isin).one()

            # Attempt to ingest malformed OHLCV in the same uncommitted transaction
            bad_prices = pd.DataFrame(
                {
                    "date": [date(2025, 4, 1)],
                    "open": [100.0],
                    "high": [105.0],
                    "low": [98.0],
                    "close": [-10.0],
                    "volume": [100],
                }
            )
            with pytest.raises(ValueError, match="OHLCV validation failed"):
                ingest_ohlcv(session, inst.id, bad_prices, source="synthetic")

            # Simulate caller transaction rollback on failure
            session.rollback()

            # Verify zero rows persisted across clean verification session
            with Session(bind=pg_test_engine) as verify_sess:
                assert verify_sess.query(Instrument).filter_by(isin=unique_isin).count() == 0
                assert verify_sess.query(ExchangeListing).filter_by(symbol=unique_sym).count() == 0
                assert verify_sess.query(MarketPrice).count() == 0
                assert verify_sess.query(DailyReturn).count() == 0
        finally:
            # Ensure cleanup even if assertions fail mid-test
            session.rollback()
            session.close()
