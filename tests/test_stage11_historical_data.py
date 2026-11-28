"""
StockPile — Phase 1 Stage 1.1 Historical Market-Data, Universe & Provenance Suite

Tests survivorship-aware listing/delisting boundaries, half-open `[from, to)` index
constituent intervals with PostgreSQL GiST exclusion enforcement, Decimal market-price
validation & storage, deterministic batch SHA-256 idempotency, Synthetic/Local CSV
adapters, atomic rollback, and `/api/v1/data/batches` auth/pagination/filtering.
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
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session

from backend.app.config import Environment, Settings, settings
from backend.app.core.security import hash_password
from backend.app.data.ingestion.batches import (
    compute_canonical_checksum,
    ingest_constituents_csv_batch,
    ingest_index_ohlcv_csv_batch,
    ingest_ohlcv_csv_batch,
    ingest_universe_csv_batch,
    sanitize_batch_metadata,
)
from backend.app.data.ingestion.csv_loader import (
    CSVSchemaError,
    parse_index_constituents_csv,
    parse_ohlcv_csv,
    parse_universe_csv,
)
from backend.app.data.ingestion.instrument_loader import ingest_instruments
from backend.app.data.ingestion.price_loader import ingest_ohlcv
from backend.app.data.ingestion.universe import (
    get_eligible_instruments,
    get_index_constituents_as_of,
    ingest_index_constituents,
    intervals_overlap,
    is_instrument_eligible_on_date,
)
from backend.app.data.providers.local_csv import LocalCSVDataProvider
from backend.app.data.providers.synthetic import (
    SYNTHETIC_PROVIDER_SOURCE,
    SyntheticResearchProvider,
)
from backend.app.data.validation.validators import OHLCVValidator
from backend.app.database.models.instrument import (
    Exchange,
    IndexConstituent,
    Instrument,
    ListingStatus,
)
from backend.app.database.models.market_data import (
    DailyReturn,
    IngestionBatch,
    MarketIndex,
    MarketPrice,
)
from backend.app.database.models.user import User
from backend.app.database.session import get_db
from backend.app.main import app


def _get_test_db_sync_url() -> str | None:
    raw = os.environ.get("TEST_DATABASE_URL") or dotenv_values(".env").get("TEST_DATABASE_URL")
    if not raw:
        return None
    url = make_url(raw).set(drivername="postgresql+psycopg2").render_as_string(hide_password=False)
    if "stockpile_test_db" not in url:
        raise RuntimeError("Refusing to run Stage 1.1 DB tests outside stockpile_test_db")
    return url


def _get_test_db_async_url() -> str | None:
    raw = os.environ.get("TEST_DATABASE_URL") or dotenv_values(".env").get("TEST_DATABASE_URL")
    if not raw:
        return None
    url = make_url(raw).set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)
    if "stockpile_test_db" not in url:
        raise RuntimeError("Refusing to run Stage 1.1 DB tests outside stockpile_test_db")
    return url


@pytest.fixture(scope="module")
def pg_test_engine():
    url = _get_test_db_sync_url()
    if url is None:
        pytest.skip("TEST_DATABASE_URL not configured")
    eng = create_engine(url, future=True)
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture
def db_session(pg_test_engine):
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
# Unit Tests: Provider Contracts, CSV Parsers, Hardened OHLCV
# ═══════════════════════════════════════════════════════════════════


class TestProvidersAndCSVValidation:
    def test_default_off_external_provider_boundary_preserved(self):
        assert settings.trading_mode.value == "PAPER"
        assert settings.analysis_allow_provider_fallback is False
        assert settings.is_external_provider_permitted is False

        prod = Settings(
            app_env=Environment.PRODUCTION,
            yfinance_enabled=True,
            analysis_allow_provider_fallback=True,
        )
        assert prod.is_external_provider_permitted is False

    def test_synthetic_provider_provenance_and_data_integrity(self):
        provider = SyntheticResearchProvider(seed=7)
        info = provider.get_provider_info()
        assert info.is_synthetic is True
        assert info.is_official_feed is False
        assert info.provenance_tier == "synthetic"

        univ_2023 = provider.get_universe_snapshots(as_of=date(2023, 6, 1))
        assert set(univ_2023["symbol"]) >= {"SYNTH_ALPHA", "SYNTH_BETA", "SYNTH_GAMMA", "SYNTH_DELTA"}
        assert bool((univ_2023["is_synthetic"] == True).all())  # noqa: E712
        assert bool((univ_2023["is_official_feed"] == False).all())  # noqa: E712

        # SYNTH_GAMMA delisted on 2024-06-28: included on 2024-06-28, excluded on 2024-06-29
        on_delist = provider.get_universe_snapshots(as_of=date(2024, 6, 28))
        after_delist = provider.get_universe_snapshots(as_of=date(2024, 6, 29))
        assert "SYNTH_GAMMA" in set(on_delist["symbol"])
        assert "SYNTH_GAMMA" not in set(after_delist["symbol"])

        px = provider.get_historical_prices("SYNTH_ALPHA", "NSE", date(2024, 1, 2), date(2024, 2, 15))
        assert not px.empty
        assert bool((px["is_synthetic"] == True).all())  # noqa: E712
        assert (px["source"] == SYNTHETIC_PROVIDER_SOURCE).all()
        assert OHLCVValidator().validate(px).valid is True

        # Contract stub returns schema without performing corporate-action adjustment
        ca = provider.get_corporate_actions("SYNTH_ALPHA", "NSE")
        assert ca.empty
        assert {"action_type", "ex_date", "ratio_numerator"}.issubset(ca.columns)

    def test_ohlcv_validator_rejects_nonfinite_booleans_and_optional_violations(self):
        base = pd.DataFrame(
            {
                "date": pd.date_range("2025-01-01", periods=2, freq="B"),
                "open": [100.0, 102.0],
                "high": [105.0, 106.0],
                "low": [98.0, 100.0],
                "close": [103.0, 104.0],
                "volume": [10_000, 12_000],
            }
        )
        assert OHLCVValidator().validate(base).valid is True

        # Non-finite inf
        bad_inf = base.copy()
        bad_inf.loc[0, "high"] = np.inf
        res_inf = OHLCVValidator().validate(bad_inf)
        assert res_inf.valid is False
        assert res_inf.records_invalid == 1

        # Python & NumPy booleans masquerading as numeric price or volume
        bad_bool = base.copy()
        bad_bool["open"] = bad_bool["open"].astype(object)
        bad_bool.loc[1, "open"] = True
        assert OHLCVValidator().validate(bad_bool).valid is False

        bad_np_bool = base.copy()
        bad_np_bool["open"] = pd.Series([np.bool_(True), 102.0], dtype=object)
        bad_np_bool["volume"] = pd.Series([np.bool_(True), 12_000], dtype=object)
        res_np_bool = OHLCVValidator().validate(bad_np_bool)
        assert res_np_bool.valid is False
        assert any("non-numeric or non-finite" in e for e in res_np_bool.errors)

        # Envelope violations: high < open & low > close
        bad_env = base.copy()
        bad_env.loc[0, "high"] = 99.0  # < open 100.0 and < close 103.0
        assert OHLCVValidator().validate(bad_env).valid is False

        # Fractional volume
        bad_vol = base.copy()
        bad_vol["volume"] = [1000.5, 2000.0]
        assert OHLCVValidator().validate(bad_vol).valid is False

        # Optional metadata errors (negative turnover, >100% deliverable, inverted circuits)
        bad_meta = base.copy()
        bad_meta["turnover_inr"] = [-10.0, 5000.0]
        bad_meta["deliverable_pct"] = [50.0, 105.0]
        bad_meta["upper_circuit"] = [120.0, 100.0]
        bad_meta["lower_circuit"] = [90.0, 110.0]  # lower > upper
        res_meta = OHLCVValidator().validate(bad_meta)
        assert res_meta.valid is False
        assert len(res_meta.errors) >= 3

    def test_csv_parsers_local_adapter_and_malformed_rows(self):
        with pytest.raises(CSVSchemaError):
            parse_universe_csv("symbol,exchange\nRELIANCE,NSE\n")

        bad_univ = (
            "symbol,exchange,isin,listing_status,listed_date,delisted_date\n"
            "GOODCO,NSE,IN9999P01011,DELISTED,2020-01-01,2024-01-01\n"
            "BADDATE,NSE,IN9999P01029,DELISTED,2024-05-01,2024-01-01\n"
            "BADISIN,NSE,BAD-123,ACTIVE,2020-01-01,\n"
        )
        u_res = parse_universe_csv(bad_univ)
        assert len(u_res.valid_rows) == 1
        assert len(u_res.errors) == 2

        bad_const = (
            "index_name,symbol,exchange,effective_from,effective_to,weight\n"
            "SYNTH_IDX,GOODCO,NSE,2021-01-01,2023-01-01,10.2500\n"
            "SYNTH_IDX,GOODCO,NSE,2023-01-01,2023-01-01,10.0000\n"  # zero-length interval
            "SYNTH_IDX,GOODCO,NSE,2023-01-01,,120.0\n"  # > 100 weight
        )
        c_res = parse_index_constituents_csv(bad_const)
        assert len(c_res.valid_rows) == 1
        assert isinstance(c_res.valid_rows[0]["weight"], Decimal)
        assert len(c_res.errors) == 2

        bad_px = (
            "date,open,high,low,close,volume,turnover_inr,deliverable_pct\n"
            "2025-02-03,100.0,104.0,99.0,102.5,50000,5125000.00,62.50\n"
            "2025-02-04,100.0,99.0,98.0,99.5,1000,100000,40\n"  # high < open
            "2025-02-05,NaN,105.0,98.0,102.0,1000,100000,40\n"
            "2025-02-06,100.0,104.0,99.0,102.0,1000,123456789012345678901234567890.00,40\n"
        )
        p_res = parse_ohlcv_csv(bad_px)
        assert len(p_res.valid_rows) == 1
        assert len(p_res.errors) == 3

        # LocalCSV adapter never claims official_feed, executes offline, and excludes undated DELISTED
        local = LocalCSVDataProvider("custom_desktop_export")
        info = local.get_provider_info()
        assert info.is_official_feed is False
        assert info.is_synthetic is False
        assert info.provenance_tier == "local_unverified"
        local.register_universe_csv(
            csv_text=(
                "symbol,exchange,isin,listing_status,listed_date\n"
                "LOCALSYN,NSE,IN9999P01999,ACTIVE,2020-01-01\n"
                "UNDATEDDEL,NSE,IN9999P01981,DELISTED,2020-01-01\n"
            )
        )
        snap = local.get_universe_snapshots(as_of=date(2025, 1, 1))
        assert len(snap) == 1
        assert snap.iloc[0]["symbol"] == "LOCALSYN"
        assert bool(snap.iloc[0]["is_official_feed"]) is False


# ═══════════════════════════════════════════════════════════════════
# PostgreSQL Integration Tests: Stage 1.1 Schema, Constraints, Batches
# ═══════════════════════════════════════════════════════════════════


class TestStage11PostgresUniverseAndBatches:
    def test_stage11_schema_columns_constraints_and_decimal_storage(self, pg_test_engine, db_session):
        insp = inspect(pg_test_engine)
        tables = set(insp.get_table_names(schema="public"))
        assert {"index_constituents", "ingestion_batches"}.issubset(tables)

        inst_cols = {c["name"] for c in insp.get_columns("instruments")}
        assert {"listing_status", "listed_date", "delisted_date", "is_synthetic"}.issubset(inst_cols)

        mp_cols = {c["name"] for c in insp.get_columns("market_prices")}
        assert {
            "turnover_inr",
            "deliverable_pct",
            "upper_circuit",
            "lower_circuit",
            "is_suspended",
            "is_synthetic",
        }.issubset(mp_cols)

        # Seed instrument & decimal market price row
        ingest_instruments(
            db_session,
            [
                {
                    "symbol": "S11PX",
                    "exchange": Exchange.NSE,
                    "isin": "IN9999S11001",
                    "company_name": "Stage 11 Price Precision Ltd",
                    "listing_status": ListingStatus.ACTIVE,
                    "listed_date": date(2020, 1, 1),
                    "is_synthetic": True,
                }
            ],
            fail_on_error=True,
        )
        inst = db_session.query(Instrument).filter_by(isin="IN9999S11001").one()
        df = pd.DataFrame(
            {
                "date": [date(2025, 1, 15)],
                "open": [Decimal("123.4567")],
                "high": [Decimal("125.5000")],
                "low": [Decimal("122.0000")],
                "close": [Decimal("124.7500")],
                "volume": [15_000],
                "turnover_inr": [Decimal("1871250.25")],
                "deliverable_pct": [Decimal("58.35")],
                "upper_circuit": [Decimal("148.1000")],
                "lower_circuit": [Decimal("98.8000")],
                "is_suspended": [False],
            }
        )
        ingest_ohlcv(db_session, inst.id, df, source="synthetic_stage11", is_synthetic=True)
        stored = db_session.query(MarketPrice).filter_by(instrument_id=inst.id).one()
        assert isinstance(stored.close, Decimal) and stored.close == Decimal("124.7500")
        assert isinstance(stored.turnover_inr, Decimal) and stored.turnover_inr == Decimal("1871250.25")
        assert isinstance(stored.deliverable_pct, Decimal) and stored.deliverable_pct == Decimal("58.35")
        assert stored.adjusted_close is None  # raw unadjusted preserved
        assert stored.is_synthetic is True

        # Database CHECK constraint rejects invalid synthetic + official batch directly
        bad_batch = IngestionBatch(
            dataset_type="instruments",
            source="synthetic_bad",
            provenance_tier="synthetic",
            is_official_feed=True,
            is_synthetic=True,
            checksum_sha256="a" * 64,
            rows_total=1,
            rows_inserted=0,
            rows_skipped=0,
            rows_rejected=1,
        )
        with pytest.raises(IntegrityError):
            with db_session.begin_nested():
                db_session.add(bad_batch)
                db_session.flush()

        # Biconditional DB CHECK prevents provenance_tier='synthetic' with is_synthetic=False
        inconsistent_tier = IngestionBatch(
            dataset_type="instruments",
            source="inconsistent_tier",
            provenance_tier="synthetic",
            is_official_feed=False,
            is_synthetic=False,
            checksum_sha256="b" * 64,
            rows_total=1,
            rows_inserted=0,
            rows_skipped=0,
            rows_rejected=1,
        )
        with pytest.raises(IntegrityError):
            with db_session.begin_nested():
                db_session.add(inconsistent_tier)
                db_session.flush()

        # Foreign-key constraint rejects constituent referencing missing instrument
        fk_bad = IndexConstituent(
            index_name="SYNTH_FK_TEST",
            instrument_id=999_999_999,
            effective_from=date(2024, 1, 1),
            source="synthetic_stage11",
            provenance_tier="synthetic",
            is_official_feed=False,
            is_synthetic=True,
            retrieved_at=datetime(2026, 11, 28, 12, 0, tzinfo=UTC),
        )
        with pytest.raises(IntegrityError):
            with db_session.begin_nested():
                db_session.add(fk_bad)
                db_session.flush()

    def test_listing_and_delisting_date_eligibility_boundaries(self, db_session):
        ingest_instruments(
            db_session,
            [
                {
                    "symbol": "S11DEL",
                    "exchange": Exchange.NSE,
                    "isin": "IN9999S11002",
                    "company_name": "Stage 11 Delisted On Time Ltd",
                    "listing_status": ListingStatus.DELISTED,
                    "listed_date": date(2021, 5, 10),
                    "delisted_date": date(2024, 6, 28),
                    "active": False,
                    "is_synthetic": True,
                },
                {
                    "symbol": "S11LIVE",
                    "exchange": Exchange.NSE,
                    "isin": "IN9999S11003",
                    "company_name": "Stage 11 Active NonSynth Ltd",
                    "listing_status": ListingStatus.ACTIVE,
                    "listed_date": date(2021, 5, 10),
                    "delisted_date": None,
                    "active": True,
                    "is_synthetic": False,
                },
            ],
            fail_on_error=True,
        )
        del_inst = db_session.query(Instrument).filter_by(isin="IN9999S11002").one()
        live_inst = db_session.query(Instrument).filter_by(isin="IN9999S11003").one()

        assert is_instrument_eligible_on_date(del_inst, date(2021, 5, 9), include_synthetic=True) is False
        assert is_instrument_eligible_on_date(del_inst, date(2021, 5, 10), include_synthetic=True) is True
        assert is_instrument_eligible_on_date(del_inst, date(2024, 6, 28), include_synthetic=True) is True
        assert is_instrument_eligible_on_date(del_inst, date(2024, 6, 29), include_synthetic=True) is False
        # Synthetic instrument hidden unless explicitly opted in
        assert is_instrument_eligible_on_date(del_inst, date(2023, 1, 1), include_synthetic=False) is False

        # SQL query parity
        elig_on_delist_all = {
            i.isin for i in get_eligible_instruments(db_session, date(2024, 6, 28), include_synthetic=True)
        }
        elig_after_delist_all = {
            i.isin for i in get_eligible_instruments(db_session, date(2024, 6, 29), include_synthetic=True)
        }
        elig_no_synth = {
            i.isin for i in get_eligible_instruments(db_session, date(2024, 6, 28), include_synthetic=False)
        }
        assert {"IN9999S11002", "IN9999S11003"}.issubset(elig_on_delist_all)
        assert "IN9999S11002" not in elig_after_delist_all
        assert "IN9999S11003" in elig_after_delist_all
        assert "IN9999S11002" not in elig_no_synth
        assert live_inst.isin in elig_no_synth

    def test_index_membership_half_open_and_overlap_exclusion(self, db_session):
        assert intervals_overlap(date(2020, 1, 1), date(2024, 6, 28), date(2024, 6, 28), None) is False
        assert intervals_overlap(date(2020, 1, 1), date(2024, 6, 29), date(2024, 6, 28), None) is True

        ingest_instruments(
            db_session,
            [
                {
                    "symbol": "S11IDX1",
                    "exchange": Exchange.NSE,
                    "isin": "IN9999S11004",
                    "listing_status": ListingStatus.DELISTED,
                    "listed_date": date(2019, 1, 1),
                    "delisted_date": date(2024, 6, 28),
                    "is_synthetic": True,
                },
                {
                    "symbol": "S11IDX2",
                    "exchange": Exchange.NSE,
                    "isin": "IN9999S11005",
                    "listing_status": ListingStatus.ACTIVE,
                    "listed_date": date(2020, 1, 1),
                    "is_synthetic": True,
                },
            ],
            fail_on_error=True,
        )
        i1 = db_session.query(Instrument).filter_by(isin="IN9999S11004").one()
        i2 = db_session.query(Instrument).filter_by(isin="IN9999S11005").one()
        ts = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)

        # Adjacent half-open re-entry for i2 [2020-01-01, 2022-01-01) and [2024-06-28, None) allowed
        res = ingest_index_constituents(
            db_session,
            "SYNTH_TEST_IDX",
            [
                {
                    "instrument_id": i1.id,
                    "effective_from": date(2020, 1, 1),
                    "effective_to": date(2024, 6, 28),
                    "weight": Decimal("40.2500"),
                },
                {
                    "instrument_id": i2.id,
                    "effective_from": date(2020, 1, 1),
                    "effective_to": date(2022, 1, 1),
                    "weight": Decimal("59.7500"),
                },
                {
                    "instrument_id": i2.id,
                    "effective_from": date(2024, 6, 28),
                    "effective_to": None,
                    "weight": Decimal("100.0000"),
                },
            ],
            source="synthetic_stage11",
            retrieved_at=ts,
            is_synthetic=True,
        )
        assert res == {"inserted": 3, "skipped": 0, "rejected": []}

        # Historical lookup: 2021-06-01 has i1 + i2; 2023-06-01 has only i1; 2024-06-28 has only i2 (i1 exited at effective_to)
        m_2021 = {inst.isin for _, inst in get_index_constituents_as_of(db_session, "SYNTH_TEST_IDX", date(2021, 6, 1), include_synthetic=True)}
        m_2023 = {inst.isin for _, inst in get_index_constituents_as_of(db_session, "SYNTH_TEST_IDX", date(2023, 6, 1), include_synthetic=True)}
        m_2024 = {inst.isin: c.weight for c, inst in get_index_constituents_as_of(db_session, "SYNTH_TEST_IDX", date(2024, 6, 28), include_synthetic=True)}
        assert m_2021 == {"IN9999S11004", "IN9999S11005"}
        assert m_2023 == {"IN9999S11004"}
        assert set(m_2024.keys()) == {"IN9999S11005"}
        assert m_2024["IN9999S11005"] == Decimal("100.0000")

        # Overlapping interval rejected by transactional loader
        with pytest.raises(ValueError, match="Overlapping constituent interval"):
            ingest_index_constituents(
                db_session,
                "SYNTH_TEST_IDX",
                [
                    {
                        "instrument_id": i1.id,
                        "effective_from": date(2024, 1, 1),
                        "effective_to": date(2025, 1, 1),
                    }
                ],
                source="synthetic_stage11",
                retrieved_at=ts,
                is_synthetic=True,
            )

        # Direct ORM insert bypassing loader MUST ALSO be rejected by PostgreSQL GiST ExcludeConstraint
        raw_overlap = IndexConstituent(
            index_name="SYNTH_TEST_IDX",
            instrument_id=i2.id,
            effective_from=date(2024, 7, 1),
            effective_to=None,
            weight=Decimal("50.0000"),
            source="synthetic_stage11",
            provenance_tier="synthetic",
            is_official_feed=False,
            is_synthetic=True,
            retrieved_at=ts,
        )
        with pytest.raises(IntegrityError):
            with db_session.begin_nested():
                db_session.add(raw_overlap)
                db_session.flush()

    def test_deterministic_batch_checksum_and_repeated_import_idempotency(self, db_session):
        csv_a = (
            "symbol,exchange,isin,company_name,listing_status,listed_date\r\n"
            "S11B1,NSE,IN9999S11006,Batch One Ltd,ACTIVE,2020-01-01\r\n"
        )
        csv_b = "\ufeff" + csv_a.replace("\r\n", "\n")
        assert compute_canonical_checksum(csv_a) == compute_canonical_checksum(csv_b)

        first = ingest_universe_csv_batch(
            db_session,
            csv_a,
            source="local_csv_test",
            is_synthetic=False,
        )
        assert first.duplicate_batch is False
        assert first.provenance_tier == "local_unverified"
        assert first.is_official_feed is False
        assert first.rows_inserted == 1

        # Repeated import with BOM + LF line endings skips without creating a second batch record
        second = ingest_universe_csv_batch(
            db_session,
            csv_b,
            source="local_csv_test",
            is_synthetic=False,
        )
        assert second.duplicate_batch is True
        assert second.batch_id == first.batch_id
        assert second.rows_inserted == 0
        assert (
            db_session.query(IngestionBatch)
            .filter_by(dataset_type="instruments", source="local_csv_test")
            .count()
            == 1
        )

        # Metadata sanitizer strips nested path/secret keys across dicts and lists
        assert sanitize_batch_metadata(
            {
                "file_path": "/secret/dir.csv",
                "api_key": "abc",
                "sources": [{"file_path": "/hidden.csv", "ok": 1}],
                "exchange": "NSE",
            }
        ) == {"sources": [{"ok": 1}], "exchange": "NSE"}

        # Cross-instrument identical OHLCV CSV text must NOT collide across distinct instruments
        ingest_instruments(
            db_session,
            [{"symbol": "S11B2", "exchange": Exchange.NSE, "isin": "IN9999S11007", "is_synthetic": True}],
            fail_on_error=True,
        )
        inst = db_session.query(Instrument).filter_by(isin="IN9999S11006").one()
        inst2 = db_session.query(Instrument).filter_by(isin="IN9999S11007").one()
        px_csv = (
            "date,open,high,low,close,volume,turnover_inr\n"
            "2025-02-03,100.00,103.00,99.00,102.00,25000,2550000.00\n"
        )
        px_b1 = ingest_ohlcv_csv_batch(
            db_session,
            inst.id,
            px_csv,
            source="synthetic_csv",
            is_synthetic=True,
        )
        px_b1_other = ingest_ohlcv_csv_batch(
            db_session,
            inst2.id,
            px_csv,
            source="synthetic_csv",
            is_synthetic=True,
        )
        px_b2 = ingest_ohlcv_csv_batch(
            db_session,
            inst.id,
            px_csv,
            source="synthetic_csv",
            is_synthetic=True,
        )
        assert px_b1.provenance_tier == "synthetic"
        assert px_b1_other.duplicate_batch is False and px_b1_other.rows_inserted == 1
        assert px_b2.duplicate_batch is True

        const_csv = (
            "index_name,isin,effective_from,effective_to,weight\n"
            "SYNTH_IDX_A,IN9999S11006,2021-01-01,,12.5000\n"
            "SYNTH_IDX_B,IN9999S11006,2021-01-01,,8.2500\n"
        )
        cb_a = ingest_constituents_csv_batch(db_session, "SYNTH_IDX_A", const_csv, source="local_csv_test")
        cb_b = ingest_constituents_csv_batch(db_session, "SYNTH_IDX_B", const_csv, source="local_csv_test")
        assert cb_a.duplicate_batch is False and cb_a.rows_inserted == 1
        assert cb_b.duplicate_batch is False and cb_b.rows_inserted == 1

        idx_csv = (
            "index_name,date,open,high,low,close,volume\n"
            "SYNTH_I1,2025-02-03,20000,20150,19900,20100,\n"
            "SYNTH_I2,2025-02-03,65000,65300,64900,65200,1000\n"
        )
        ib_1 = ingest_index_ohlcv_csv_batch(db_session, "SYNTH_I1", idx_csv, source="local_csv_test")
        ib_2 = ingest_index_ohlcv_csv_batch(db_session, "SYNTH_I2", idx_csv, source="local_csv_test")
        assert ib_1.rows_inserted == 1 and ib_2.rows_inserted == 1

    def test_transaction_rollback_atomicity_on_batch_failure(self, pg_test_engine):
        tx_sess = Session(bind=pg_test_engine)
        try:
            ingest_instruments(
                tx_sess,
                [
                    {
                        "symbol": "S11RB",
                        "exchange": Exchange.NSE,
                        "isin": "IN9999S11009",
                        "is_synthetic": True,
                    }
                ],
                fail_on_error=True,
            )
            tx_sess.commit()

            inst = tx_sess.query(Instrument).filter_by(isin="IN9999S11009").one()
            # Valid constituent succeeds uncommitted, then bad OHLCV batch fails -> rollback clears both batch and constituents
            ingest_constituents_csv_batch(
                tx_sess,
                "SYNTH_RB_IDX",
                "index_name,isin,effective_from\nSYNTH_RB_IDX,IN9999S11009,2022-01-01\n",
                source="rollback_test_src",
                is_synthetic=True,
            )
            bad_px = (
                "date,open,high,low,close,volume\n"
                "2025-03-03,100,90,95,98,1000\n"  # high < low and high < close
            )
            with pytest.raises(ValueError, match="envelope"):
                ingest_ohlcv_csv_batch(
                    tx_sess,
                    inst.id,
                    bad_px,
                    source="rollback_test_src",
                    is_synthetic=True,
                )
            tx_sess.rollback()

            with Session(bind=pg_test_engine) as verify_sess:
                assert verify_sess.query(IndexConstituent).filter_by(index_name="SYNTH_RB_IDX").count() == 0
                assert verify_sess.query(IngestionBatch).filter_by(source="rollback_test_src").count() == 0
                assert verify_sess.query(MarketPrice).filter_by(instrument_id=inst.id).count() == 0
                assert verify_sess.query(DailyReturn).filter_by(instrument_id=inst.id).count() == 0
        finally:
            tx_sess.rollback()
            with Session(bind=pg_test_engine) as clean_sess:
                clean_sess.query(Instrument).filter_by(isin="IN9999S11009").delete()
                clean_sess.commit()
            tx_sess.close()


# ═══════════════════════════════════════════════════════════════════
# API Integration Tests: /api/v1/data/batches
# ═══════════════════════════════════════════════════════════════════


class TestDataBatchesAPI:
    @pytest.mark.asyncio
    async def test_data_batches_auth_filtering_pagination_and_sanitization(self, pg_test_engine):
        async_url = _get_test_db_async_url()
        if async_url is None:
            pytest.skip("TEST_DATABASE_URL not configured")

        eng = create_async_engine(async_url, future=True)
        factory = async_sessionmaker(bind=eng, class_=AsyncSession, expire_on_commit=False)

        async def _override_get_db():
            async with factory() as s:
                try:
                    yield s
                    await s.commit()
                except Exception:
                    await s.rollback()
                    raise

        app.dependency_overrides[get_db] = _override_get_db

        # Seed isolated user and 3 ingestion batches safely
        test_email = "stage11_data_user@stockpile.com"
        batch_sources = ["s11_api_src_synth", "s11_api_src_local"]
        with Session(bind=pg_test_engine) as s:
            user = User(email=test_email, password_hash=hash_password("Stage11StrongPass!"), is_active=True)
            s.add(user)
            s.add_all(
                [
                    IngestionBatch(
                        dataset_type="instruments",
                        source="s11_api_src_synth",
                        provenance_tier="synthetic",
                        is_official_feed=False,
                        is_synthetic=True,
                        checksum_sha256="1" * 64,
                        rows_total=10,
                        rows_inserted=10,
                        rows_skipped=0,
                        rows_rejected=0,
                        batch_metadata={
                            "file_path": "/internal/hidden/path.csv",
                            "token": "should-never-leak",
                            "exchange": "NSE",
                        },
                    ),
                    IngestionBatch(
                        dataset_type="market_prices",
                        source="s11_api_src_local",
                        provenance_tier="local_unverified",
                        is_official_feed=False,
                        is_synthetic=False,
                        checksum_sha256="2" * 64,
                        rows_total=25,
                        rows_inserted=25,
                        rows_skipped=0,
                        rows_rejected=0,
                        batch_metadata={"exchange": "NSE"},
                    ),
                ]
            )
            s.commit()

        try:
            async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                # 1. Require auth
                unauth = await client.get("/api/v1/data/batches")
                assert unauth.status_code in (401, 403)

                login = await client.post(
                    "/api/v1/auth/login",
                    json={"email": test_email, "password": "Stage11StrongPass!"},
                )
                assert login.status_code == 200
                headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

                # 2. Paginated list & path/secret metadata scrubbing
                resp = await client.get("/api/v1/data/batches?limit=1&offset=0", headers=headers)
                assert resp.status_code == 200
                body = resp.json()
                assert body["total"] == 2
                assert body["limit"] == 1
                assert len(body["items"]) == 1

                # 3. Safe filtering by provenance_tier / is_synthetic / dataset_type
                synth_resp = await client.get(
                    "/api/v1/data/batches?provenance_tier=synthetic&is_synthetic=true&dataset_type=instruments",
                    headers=headers,
                )
                assert synth_resp.status_code == 200
                s_body = synth_resp.json()
                assert s_body["total"] == 1
                item = s_body["items"][0]
                assert item["source"] == "s11_api_src_synth"
                assert item["is_synthetic"] is True
                assert item["is_official_feed"] is False
                assert item["metadata"] == {"exchange": "NSE"}
                assert "file_path" not in str(s_body)
                assert "should-never-leak" not in str(s_body)

                # 4. Invalid dataset_type, provenance_tier, or whitespace-only source rejected cleanly (422)
                assert (
                    await client.get("/api/v1/data/batches?dataset_type=bad_table", headers=headers)
                ).status_code == 422
                assert (
                    await client.get("/api/v1/data/batches?provenance_tier=secret", headers=headers)
                ).status_code == 422
                assert (
                    await client.get("/api/v1/data/batches?source=%20%20", headers=headers)
                ).status_code == 422
        finally:
            app.dependency_overrides.clear()
            await eng.dispose()
            with Session(bind=pg_test_engine) as clean_s:
                clean_s.query(IngestionBatch).filter(IngestionBatch.source.in_(batch_sources)).delete(
                    synchronize_session=False
                )
                clean_s.query(User).filter_by(email=test_email).delete(synchronize_session=False)
                clean_s.commit()

    def test_market_index_decimal_and_api_db_error_handling(self, db_session):
        ts = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
        idx = MarketIndex(
            name="SYNTH_S11_IDX",
            date=date(2025, 1, 2),
            open=Decimal("23000.1234"),
            high=Decimal("23150.5678"),
            low=Decimal("22950.0000"),
            close=Decimal("23100.2500"),
            volume=None,
            is_synthetic=True,
            source="synthetic_stage11",
            retrieved_at=ts,
        )
        db_session.add(idx)
        db_session.flush()
        loaded = db_session.query(MarketIndex).filter_by(name="SYNTH_S11_IDX").one()
        assert loaded.open == Decimal("23000.1234")
        assert loaded.is_synthetic is True

    @pytest.mark.asyncio
    async def test_data_batches_sanitizes_internal_db_errors(self, pg_test_engine):
        from backend.app.core.dependencies import get_current_user

        class _BrokenSession:
            async def execute(self, *args, **kwargs):
                raise SQLAlchemyError("sensitive postgresql://user:secret@host/db detail")

        async def _fake_user():
            return User(email="err@stockpile.com", password_hash="unused", is_active=True)

        async def _broken_db():
            yield _BrokenSession()

        app.dependency_overrides[get_current_user] = _fake_user
        app.dependency_overrides[get_db] = _broken_db
        try:
            async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.get("/api/v1/data/batches")
                assert resp.status_code == 500
                assert resp.json() == {"detail": "Internal database error"}
                assert "secret" not in resp.text and "postgresql://" not in resp.text
        finally:
            app.dependency_overrides.clear()
