"""
StockPile — Phase 1 Stage 1.4 Workstream 2 Comprehensive Unit & Causality Suite

Tests:
1. Canonical 22-field FactorSpec registry, static validation, zero eval(), zero log returns.
2. Stage 1.1 provenance hardening, metadata string-value scrubbing & INR-only enforcement.
3. Additive data_loader.py extensions (27+ Fundamental cols, turnover_inr, deliverable_pct,
   <= 500 universe guard across all 3 modes, zero DailyReturn/QuarterlyResult/Instrument.active).
4. PIT single-track TTM accounting (Q4 synthesis, restatement drift, rolling Q2 OCF/FCF,
   no EPS summation, TE fallback, negative TE ROE rejection, Financial exclusions, Piotroski >= 5).
5. Clean-slice corporate action handling (`RIGHTS`/`MERGER` quarantine + recovery, first-bar
   dividend edge, cash-accrual split-before-dividend, same-day split+dividend, div_yield_ttm
   split scaling, bit-identical incremental cache vs fresh per-date slicing).
6. Cross-sectional processing (`ZERO_VARIANCE`, breadth 20/25 gates, MAD before sector/OLS,
   tie-safe quintiles) & deterministic 7-category missingness precedence.
7. Expanded N=36, T=1,008 Level-1 synthetic panel checks: Future-Truncation PIT invariance
   (canary test), delisting baseline vs -100% stress scenario, deterministic hash replay,
   and strict `L1_TECHNICAL` synthetic cap (zero PostgreSQL DB writes!).
"""
from __future__ import annotations

import ast
import asyncio
import math
import pathlib
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from backend.app.backtesting.data_loader import (
    MAX_UNIVERSE_INSTRUMENTS,
    load_historical_dataset_from_db,
    load_research_dataset_bundle_from_db,
)
from backend.app.backtesting.types import (
    BacktestConfig,
    FundamentalRecord,
    MarketCapRecord,
    PriceBar,
    UniverseSpec,
)
from backend.app.data.ingestion.batches import (
    execute_idempotent_batch,
    ingest_fundamentals_csv_batch,
    sanitize_batch_metadata,
)
from backend.app.data.ingestion.fundamental_loader import (
    effective_publication_trading_date,
    ingest_fundamentals,
    validate_inr_monetary_unit,
)
from backend.app.data.ingestion.index_loader import ingest_index_ohlcv
from backend.app.data.ingestion.price_loader import ingest_ohlcv
from backend.app.data.ingestion.universe import ingest_index_constituents
from backend.app.database.models.fundamental import Fundamental
from backend.app.database.models.instrument import (
    Exchange,
    ExchangeListing,
    IndexConstituent,
    Instrument,
    ListingStatus,
)
from backend.app.database.models.market_data import (
    IngestionBatch,
    MarketIndex,
    MarketPrice,
)
from backend.app.research import (
    FACTOR_REGISTRY,
    FACTOR_SPEC_FIELD_COUNT,
    MISSING_REASON_PRECEDENCE,
    FactorSpec,
    MissingReason,
    PITPanelBuilder,
    PITPanelConfig,
    adjust_ohlcv_clean_slice_as_of,
    aggregate_pit_ttm_fundamentals,
    compute_forward_return_for_instrument,
    get_factor_spec,
    process_cross_section_date,
    reject_log_return_columns,
    resolve_highest_precedence_reason,
    validate_return_convention,
)
from backend.app.research.factors import (
    compute_atomic_factor_for_instrument,
    evaluate_upstream_liquidity_gate,
)
from tests.fixtures.stage14_synthetic_fixture import (
    build_stage14_level1_synthetic_bundle,
)

_IST = ZoneInfo("Asia/Kolkata")


# ═══════════════════════════════════════════════════════════════════════════════
# Lightweight In-Memory DB Doubles (Zero PostgreSQL Mutations)
# ═══════════════════════════════════════════════════════════════════════════════


class _FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> _FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._rows)

    def scalar_one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None


class _FakeSyncQuery:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def filter(self, *_args: Any, **_kwargs: Any) -> _FakeSyncQuery:
        return self

    def all(self) -> list[Any]:
        return list(self._rows)


class _FakeSyncSession:
    """In-memory SQLAlchemy Session double verifying ingestion guard paths without touching PG."""

    def __init__(self, *, tables: dict[Any, list[Any]] | None = None) -> None:
        self.tables = tables or {}
        self.added: list[Any] = []
        self.flushed = 0

    def get(self, model: Any, ident: Any) -> Any:
        for obj in self.tables.get(model, []):
            if getattr(obj, "id", None) == ident:
                return obj
        return None

    def query(self, model: Any) -> _FakeSyncQuery:
        return _FakeSyncQuery(self.tables.get(model, []))

    def execute(self, stmt: Any) -> _FakeResult:
        # Inspect target model from SQLAlchemy Select entity cleanly
        desc = getattr(stmt, "column_descriptions", None)
        if desc:
            ent = desc[0].get("entity")
            return _FakeResult(self.tables.get(ent, []))
        return _FakeResult([])

    def add(self, obj: Any) -> None:
        self.added.append(obj)
        cls = type(obj)
        self.tables.setdefault(cls, []).append(obj)

    def flush(self) -> None:
        self.flushed += 1


class _FakeAsyncSession:
    """In-memory AsyncSession double serving fake ORM rows in table order."""

    def __init__(self, queued_responses: list[list[Any]]) -> None:
        self._queue = list(queued_responses)

    async def execute(self, _stmt: Any) -> _FakeResult:
        if not self._queue:
            return _FakeResult([])
        return _FakeResult(self._queue.pop(0))


# ═══════════════════════════════════════════════════════════════════════════════
# 1. Registry, Static Security & Contract Tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestRegistryAndStaticSafety:
    def test_22_field_factor_spec_and_tier_a_uniqueness(self):
        from dataclasses import fields

        assert len(fields(FactorSpec)) == FACTOR_SPEC_FIELD_COUNT == 22
        assert len(FACTOR_REGISTRY) == 21

        tier_a = [item.spec for item in FACTOR_REGISTRY.values() if item.spec.is_tier_a_primary]
        assert len(tier_a) == 5
        assert {s.family for s in tier_a} == {"MOMENTUM", "VALUE", "QUALITY", "LOW_VOL", "REVERSAL"}
        assert {s.factor_code for s in tier_a} == {
            "mom_12_1",
            "val_ep_ttm",
            "qual_roe_ttm",
            "low_vol_60d",
            "rev_1m",
        }

        for item in FACTOR_REGISTRY.values():
            d22 = item.spec.to_spec_22_dict()
            assert len(d22) == 22
            assert len(item.code_sha256) == 64

    def test_rejects_dynamic_expressions_eval_and_log_returns(self):
        with pytest.raises(ValueError, match="Dynamic or invalid factor_code"):
            get_factor_spec("close * 2")
        with pytest.raises(ValueError, match="Dynamic or invalid factor_code"):
            get_factor_spec("__import__('os').system('ls')")
        with pytest.raises(KeyError):
            get_factor_spec("nonexistent_factor")
        with pytest.raises(ValueError, match="return_convention='simple'"):
            validate_return_convention("log")
        with pytest.raises(ValueError, match="Prohibited log-return column"):
            reject_log_return_columns(["date", "close", "log_return_252d"])

        # AST audit: zero eval/exec/compile/yaml calls across backend/app/research/
        research_dir = pathlib.Path("backend/app/research")
        for py_file in research_dir.glob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    assert node.func.id not in {"eval", "exec", "compile"}, f"Forbidden {node.func.id} in {py_file}"

    def test_no_forbidden_table_or_active_flag_references(self):
        forbidden = ("DailyReturn", "QuarterlyResult", "Instrument.active")
        for p in [*pathlib.Path("backend/app/research").glob("*.py"), pathlib.Path("backend/app/backtesting/data_loader.py")]:
            src = p.read_text(encoding="utf-8")
            # Exclude docstrings/comments by checking executable AST/attribute nodes cleanly
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if isinstance(node, ast.Name) and node.id in {"DailyReturn", "QuarterlyResult"}:
                    raise AssertionError(f"Prohibited ORM reference {node.id} in {p}")
                if isinstance(node, ast.Attribute) and node.attr == "active":
                    val_id = getattr(node.value, "id", "")
                    if val_id in {"Instrument", "inst", "instrument"}:
                        raise AssertionError(f"Prohibited mutable Instrument.active access in {p}")
            _ = forbidden


# ═══════════════════════════════════════════════════════════════════════════════
# 2. Ingestion Provenance, Value Sanitization, Units & Calendar Tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestIngestionHardening:
    def test_sanitize_batch_metadata_scrubs_embedded_value_secrets(self):
        cleaned = sanitize_batch_metadata(
            {
                "file_path": "/secret/dir.csv",
                "api_key": "abc",
                "sources": [{"file_path": "/hidden.csv", "ok": 1}],
                "exchange": "NSE",
                "diag_note": (
                    r"loaded from D:\Private\feeds\prices.csv and C:/Users/bob/data.csv using "
                    "https://example.com/feed/prices.csv and "
                    "postgresql+asyncpg://admin:SuperSecret@localhost:5432/stockpile_db "
                    "and /home/ops/.env.prod Bearer tok_1234567890abcd api_key=XYZ999 "
                    "secret_key=SEC111 client_secret=SEC222 auth_key=AK333 db_password=PW444 "
                    "refresh_token=RT555 key=GEN666"
                ),
                "digest": "b" * 64,
            }
        )
        assert cleaned is not None
        assert cleaned["sources"] == [{"ok": 1}]
        assert cleaned["exchange"] == "NSE"
        assert cleaned["digest"] == "b" * 64
        note = cleaned["diag_note"]
        for leaked in (
            "D:\\Private",
            "C:/Users/bob",
            "https://example.com",
            "SuperSecret",
            "/home/ops",
            ".env.prod",
            "tok_1234567890abcd",
            "XYZ999",
            "SEC111",
            "SEC222",
            "AK333",
            "PW444",
            "RT555",
            "GEN666",
        ):
            assert leaked not in note
        assert "[REDACTED_PATH]" in note
        assert "[REDACTED_URL]" in note
        assert "[REDACTED_DSN]" in note
        assert "[REDACTED_SECRET]" in note

    def test_duplicate_skip_rejects_provenance_mismatch_across_loaders(self):
        ts = datetime(2025, 2, 10, 10, 0, tzinfo=UTC)
        d0 = date(2025, 2, 10)

        # 1. IngestionBatch duplicate mismatch
        existing_batch = IngestionBatch(
            dataset_type="market_prices",
            source="nse_src",
            provenance_tier="local_unverified",
            is_official_feed=False,
            is_synthetic=False,
            checksum_sha256="c" * 64,
            rows_total=1,
            rows_inserted=1,
            rows_skipped=0,
            rows_rejected=0,
        )
        sess_b = _FakeSyncSession(tables={IngestionBatch: [existing_batch]})
        with pytest.raises(ValueError, match="Provenance conflict"):
            execute_idempotent_batch(
                sess_b,  # type: ignore[arg-type]
                dataset_type="market_prices",
                source="nse_src",
                checksum_sha256="c" * 64,
                rows_total=1,
                worker_fn=lambda: (0, 0, 0, {}),
                is_official_feed=True,
                provenance_tier="official_feed",
            )

        # 2. PriceLoader duplicate skip mismatch (synthetic vs non-synthetic / source)
        existing_px = MarketPrice(
            instrument_id=1,
            trading_date=d0,
            open=Decimal("100"),
            high=Decimal("102"),
            low=Decimal("99"),
            close=Decimal("101"),
            volume=20_000,
            is_synthetic=True,
            source="synth_src",
            retrieved_at=ts,
        )
        df_px = pd.DataFrame([{"date": d0, "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "volume": 20_000}])
        sess_px = _FakeSyncSession(tables={MarketPrice: [existing_px]})
        with pytest.raises(ValueError, match="Provenance conflict"):
            ingest_ohlcv(sess_px, 1, df_px, source="synth_src", retrieved_at=ts, is_synthetic=False)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="Provenance conflict"):
            ingest_ohlcv(sess_px, 1, df_px, source="other_src", retrieved_at=ts, is_synthetic=True)  # type: ignore[arg-type]

        # 3. IndexLoader duplicate skip mismatch
        existing_idx = MarketIndex(
            name="NIFTY 50",
            date=d0,
            open=Decimal("20000"),
            high=Decimal("20100"),
            low=Decimal("19950"),
            close=Decimal("20050"),
            volume=1000,
            is_synthetic=False,
            source="nse_idx",
            retrieved_at=ts,
        )
        df_idx = pd.DataFrame([{"date": d0, "open": 20000.0, "high": 20100.0, "low": 19950.0, "close": 20050.0, "volume": 1000}])
        sess_idx = _FakeSyncSession(tables={MarketIndex: [existing_idx]})
        with pytest.raises(ValueError, match="Provenance conflict"):
            ingest_index_ohlcv(sess_idx, "NIFTY 50", df_idx, source="nse_idx", retrieved_at=ts, is_synthetic=True)  # type: ignore[arg-type]

        inst_obj = Instrument(id=1, isin="IN9999X00001", company_name="Test", listing_status=ListingStatus.ACTIVE)

        # 4. Universe IndexConstituent duplicate skip mismatch
        existing_ic = IndexConstituent(
            index_name="NIFTY 50",
            instrument_id=1,
            effective_from=d0,
            effective_to=None,
            weight=Decimal("5.0000"),
            source="src_a",
            provenance_tier="synthetic",
            is_official_feed=False,
            is_synthetic=True,
            retrieved_at=ts,
        )
        sess_ic = _FakeSyncSession(tables={Instrument: [inst_obj], IndexConstituent: [existing_ic]})
        with pytest.raises(ValueError, match="Provenance conflict"):
            ingest_index_constituents(
                sess_ic,  # type: ignore[arg-type]
                "NIFTY 50",
                [{"instrument_id": 1, "effective_from": d0, "effective_to": None, "weight": Decimal("5.0000")}],
                source="src_a",
                retrieved_at=ts,
                is_synthetic=False,
                provenance_tier="local_unverified",
            )
        with pytest.raises(ValueError, match="Provenance conflict"):
            ingest_index_constituents(
                sess_ic,  # type: ignore[arg-type]
                "NIFTY 50",
                [{"instrument_id": 1, "effective_from": d0, "effective_to": None, "weight": Decimal("5.0000")}],
                source="src_other",
                retrieved_at=ts,
                is_synthetic=True,
                provenance_tier="synthetic",
            )

        # 5. Fundamental duplicate skip source mismatch
        existing_f = Fundamental(
            instrument_id=1,
            fiscal_year=2024,
            fiscal_quarter=None,
            filing_revision=1,
            is_consolidated=True,
            is_restated=False,
            is_synthetic=False,
            period_end_date=date(2024, 3, 31),
            published_at=ts,
            revenue=Decimal("1000.00"),
            source="src_a",
            retrieved_at=ts,
        )
        sess_f = _FakeSyncSession(tables={Instrument: [inst_obj], Fundamental: [existing_f]})
        with pytest.raises(ValueError, match="Provenance conflict"):
            ingest_fundamentals(
                sess_f,  # type: ignore[arg-type]
                1,
                [
                    {
                        "fiscal_year": 2024,
                        "fiscal_quarter": None,
                        "filing_revision": 1,
                        "is_consolidated": True,
                        "period_end_date": date(2024, 3, 31),
                        "published_at": ts,
                        "revenue": Decimal("1000.00"),
                    }
                ],
                source="src_different",
                retrieved_at=ts,
                is_synthetic=False,
            )

    def test_csv_and_fundamental_loaders_reject_lakhs_crores_units_without_scaling(self):
        inst_obj = Instrument(id=1, isin="IN9999X00002", company_name="Units Co", listing_status=ListingStatus.ACTIVE)
        sess = _FakeSyncSession(tables={Instrument: [inst_obj]})
        bad_unit_csv = (
            "fiscal_year,period_end_date,published_at,monetary_unit,revenue\n"
            "2024,2024-03-31,2024-05-15T10:00:00+00:00,CRORES,1500.00\n"
        )
        with pytest.raises(ValueError, match="normalized INR"):
            ingest_fundamentals_csv_batch(sess, 1, bad_unit_csv, source="csv_test", is_synthetic=True)  # type: ignore[arg-type]

        bad_header_csv = (
            "fiscal_year,period_end_date,published_at,revenue_crores\n"
            "2024,2024-03-31,2024-05-15T10:00:00+00:00,1500.00\n"
        )
        with pytest.raises(ValueError, match="normalized INR"):
            ingest_fundamentals_csv_batch(sess, 1, bad_header_csv, source="csv_test", is_synthetic=True)  # type: ignore[arg-type]

        for col_hint in ("revenue(cr)", "revenue (lakhs)", "revenue(in cr)"):
            paren_csv = (
                f"fiscal_year,period_end_date,published_at,{col_hint}\n"
                "2024,2024-03-31,2024-05-15T10:00:00+00:00,1500.00\n"
            )
            with pytest.raises(ValueError, match="normalized INR"):
                ingest_fundamentals_csv_batch(sess, 1, paren_csv, source="csv_test", is_synthetic=True)  # type: ignore[arg-type]

        assert validate_inr_monetary_unit("INR") == "INR"
        with pytest.raises(ValueError, match="normalized INR"):
            validate_inr_monetary_unit("LAKHS")

    def test_observed_sessions_cutoff_handles_pre_2024_dates_and_1530_ist(self):
        # 2019-01-26 Saturday & 2019-01-28 Monday observed session
        observed = [date(2019, 1, 25), date(2019, 1, 28), date(2019, 1, 29)]
        # Released at 15:30 IST on Jan 25 -> must shift to next observed session Jan 28
        pub_post = datetime(2019, 1, 25, 15, 30, tzinfo=_IST)
        assert effective_publication_trading_date(pub_post, observed_sessions=observed) == date(2019, 1, 28)
        # Released at 15:29 IST on Jan 25 -> actionable on Jan 25
        pub_pre = datetime(2019, 1, 25, 15, 29, tzinfo=_IST)
        assert effective_publication_trading_date(pub_pre, observed_sessions=observed) == date(2019, 1, 25)
        # Pre-grid publication date must NOT clamp forward to ordered[0]
        pub_before_grid = datetime(2018, 6, 15, 10, 0, tzinfo=_IST)
        assert effective_publication_trading_date(pub_before_grid, observed_sessions=observed) == date(2018, 6, 15)
        old_fy = FundamentalRecord(
            1,
            2018,
            None,
            1,
            True,
            False,
            True,
            date(2018, 3, 31),
            pub_before_grid.astimezone(UTC),
            {"revenue": 1000.0, "net_profit": 100.0, "total_assets": 2000.0, "monetary_unit": "INR"},
        )
        grid_long = [date(2019, 1, 2) + timedelta(days=i) for i in range(251)]
        snap_pre = aggregate_pit_ttm_fundamentals(
            [old_fy],
            grid_long[-1],
            include_synthetic=True,
            observed_sessions=grid_long,
        )
        assert snap_pre.pnl_age_sessions is not None and snap_pre.pnl_age_sessions > 320


# ═══════════════════════════════════════════════════════════════════════════════
# 3. Additive Data Loader Extensions (`<= 500` Across All Modes, 27+ Fields)
# ═══════════════════════════════════════════════════════════════════════════════


class TestDataLoaderExtensions:
    @pytest.mark.parametrize("mode", ["explicit_instruments", "index_constituents", "all_eligible"])
    def test_enforces_500_instrument_bound_across_all_universe_modes(self, mode: str):
        too_many = [
            Instrument(id=i, isin=f"IN9999B{i:05d}", company_name=f"Co {i}", listing_status=ListingStatus.ACTIVE, is_synthetic=True)
            for i in range(1, MAX_UNIVERSE_INSTRUMENTS + 2)
        ]
        fake_db = _FakeAsyncSession([too_many])
        univ = UniverseSpec(
            mode=mode,  # type: ignore[arg-type]
            instrument_ids=tuple(range(1, MAX_UNIVERSE_INSTRUMENTS + 2)) if mode == "explicit_instruments" else (),
            index_name="NIFTY 500" if mode == "index_constituents" else None,
            include_synthetic=True,
        )
        cfg = BacktestConfig(
            strategy_name="bounds_check",
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 31),
            universe=univ,
            benchmark_name=None,
        )
        with pytest.raises(ValueError, match="exceeds maximum bound"):
            asyncio.run(load_historical_dataset_from_db(fake_db, cfg))  # type: ignore[arg-type]

    def test_preserves_27_fundamental_fields_and_liquidity_fields(self):
        d0 = date(2024, 2, 1)
        ts = datetime(2024, 2, 1, 10, 0, tzinfo=UTC)
        inst = Instrument(id=1, isin="IN9999DL0001", company_name="Loader Test", sector="IT", listing_status=ListingStatus.ACTIVE, is_synthetic=True)
        listing = ExchangeListing(instrument_id=1, exchange=Exchange.NSE, symbol="LDT", is_primary=True)
        px = MarketPrice(
            instrument_id=1,
            trading_date=d0,
            open=Decimal("100"),
            high=Decimal("105"),
            low=Decimal("98"),
            close=Decimal("102"),
            volume=50_000,
            turnover_inr=Decimal("5100000.00"),
            deliverable_pct=Decimal("64.25"),
            is_synthetic=True,
            source="test_src",
            retrieved_at=ts,
        )
        fund = Fundamental(
            instrument_id=1,
            fiscal_year=2024,
            fiscal_quarter=None,
            filing_revision=1,
            is_consolidated=True,
            is_restated=False,
            is_synthetic=True,
            period_end_date=date(2024, 3, 31),
            published_at=ts,
            revenue=Decimal("1000.00"),
            gross_profit=Decimal("400.00"),
            operating_profit=Decimal("220.00"),
            net_profit=Decimal("150.00"),
            total_assets=Decimal("2000.00"),
            total_liabilities=Decimal("800.00"),
            current_assets=Decimal("500.00"),
            current_liabilities=Decimal("250.00"),
            long_term_debt=Decimal("300.00"),
            retained_earnings=Decimal("450.00"),
            operating_cash_flow=Decimal("180.00"),
            free_cash_flow=Decimal("120.00"),
            shares_outstanding=Decimal("1000000.00"),
            source="test_src",
            retrieved_at=ts,
        )
        batch = IngestionBatch(
            dataset_type="market_prices",
            source="test_src",
            provenance_tier="synthetic",
            is_official_feed=False,
            is_synthetic=True,
            checksum_sha256="d" * 64,
            rows_total=1,
            rows_inserted=1,
            rows_skipped=0,
            rows_rejected=0,
        )
        # Order of executes in _load_dataset_core(load_vix=True, benchmark_name=None):
        # 1: inst, 2: listings, 3: price, 4: ca, 5: fund, 6: mcap, 7: vix, 8: batches
        fake_db = _FakeAsyncSession([[inst], [listing], [px], [], [fund], [], [], [batch]])
        cfg = BacktestConfig(
            strategy_name="research_bundle",
            start_date=d0,
            end_date=d0,
            universe=UniverseSpec(mode="all_eligible", include_synthetic=True),
            benchmark_name=None,
        )
        bundle = asyncio.run(load_research_dataset_bundle_from_db(fake_db, cfg, load_vix=True))  # type: ignore[arg-type]
        rec_f = bundle.dataset.fundamentals_by_instrument[1][0]
        assert rec_f.metrics["gross_profit"] == 400.0
        assert rec_f.metrics["total_assets"] == 2000.0
        assert rec_f.metrics["total_liabilities"] == 800.0
        assert rec_f.metrics["operating_cash_flow"] == 180.0
        assert rec_f.metrics["monetary_unit"] == "INR"
        liq = bundle.bar_liquidity_by_instrument[1][d0]
        assert liq.turnover_inr == Decimal("5100000.00")
        assert liq.deliverable_pct == Decimal("64.25")


# ═══════════════════════════════════════════════════════════════════════════════
# 4. PIT TTM Accounting Rules & Book Equity Fallback Tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestPITAccountingAndTTM:
    def test_book_equity_fallback_and_bans_book_value_times_shares(self):
        as_of = date(2022, 6, 15)
        f_ta_tl = FundamentalRecord(
            instrument_id=1,
            fiscal_year=2022,
            fiscal_quarter=None,
            filing_revision=1,
            is_consolidated=True,
            is_restated=False,
            is_synthetic=True,
            period_end_date=date(2022, 3, 31),
            published_at=datetime(2022, 5, 10, 10, 0, tzinfo=_IST).astimezone(UTC),
            metrics={
                "total_assets": 5000.0,
                "total_liabilities": 2200.0,
                "book_value": 99.0,  # should NEVER be multiplied by shares_outstanding!
                "shares_outstanding": 1000.0,
                "monetary_unit": "INR",
            },
        )
        snap = aggregate_pit_ttm_fundamentals([f_ta_tl], as_of, include_synthetic=True)
        assert snap.book_equity_pit == pytest.approx(2800.0)
        assert snap.book_equity_source == "assets_minus_liabilities"

        # Without TA/TL, book_value * shares_outstanding must NEVER be used
        f_bv_only = replace(
            f_ta_tl,
            metrics={"book_value": 99.0, "shares_outstanding": 1000.0, "monetary_unit": "INR"},
        )
        snap2 = aggregate_pit_ttm_fundamentals([f_bv_only], as_of, include_synthetic=True)
        assert snap2.book_equity_pit is None
        assert snap2.book_equity_source is None

    def test_q4_synthesis_and_restatement_drift_fallback(self):
        q1 = FundamentalRecord(1, 2021, 1, 1, True, False, True, date(2020, 6, 30), datetime(2020, 8, 5, 10, 0, tzinfo=UTC), {"revenue": 250.0, "net_profit": 25.0, "gross_profit": 100.0, "operating_profit": 40.0})
        q2 = FundamentalRecord(1, 2021, 2, 1, True, False, True, date(2020, 9, 30), datetime(2020, 11, 5, 10, 0, tzinfo=UTC), {"revenue": 260.0, "net_profit": 26.0, "gross_profit": 104.0, "operating_profit": 42.0})
        q3 = FundamentalRecord(1, 2021, 3, 1, True, False, True, date(2020, 12, 31), datetime(2021, 2, 5, 10, 0, tzinfo=UTC), {"revenue": 270.0, "net_profit": 27.0, "gross_profit": 108.0, "operating_profit": 44.0})
        fy = FundamentalRecord(1, 2021, None, 1, True, False, True, date(2021, 3, 31), datetime(2021, 5, 15, 10, 0, tzinfo=UTC), {"revenue": 1080.0, "net_profit": 108.0, "gross_profit": 432.0, "operating_profit": 176.0})
        snap = aggregate_pit_ttm_fundamentals([q1, q2, q3, fy], date(2021, 6, 1), include_synthetic=True)
        assert snap.pnl_method == "quarterly_ttm_with_synthesized_q4"
        assert snap.revenue_ttm == pytest.approx(1080.0)
        assert snap.net_profit_ttm == pytest.approx(108.0)

        # Inconsistent FY restatement (rev=2 drops FY revenue below Q1+Q2+Q3!) triggers warning & annual fallback
        fy_restated = replace(
            fy,
            filing_revision=2,
            is_restated=True,
            published_at=datetime(2021, 6, 5, 10, 0, tzinfo=UTC),
            metrics={"revenue": 600.0, "net_profit": 50.0, "gross_profit": 200.0, "operating_profit": 80.0},
        )
        snap_drift = aggregate_pit_ttm_fundamentals([q1, q2, q3, fy, fy_restated], date(2021, 6, 20), include_synthetic=True)
        assert any("RESTATEMENT_DRIFT_WARNING" in w for w in snap_drift.warnings)
        assert snap_drift.is_annual_fallback is True
        assert snap_drift.pnl_method == "annual_fallback"
        assert snap_drift.revenue_ttm == pytest.approx(600.0)

        # Multi-year regression test: prior-year FY2020 Q1-Q4 must NOT override restated FY2021 fallback
        prior_qs = [
            FundamentalRecord(1, 2020, q_num, 1, True, False, True, date(2019 if q_num < 4 else 2020, {1: 6, 2: 9, 3: 12, 4: 3}[q_num], {1: 30, 2: 30, 3: 31, 4: 31}[q_num]), datetime(2020, 5, 1, 10, 0, tzinfo=UTC), {"revenue": 200.0, "net_profit": 20.0, "gross_profit": 80.0, "operating_profit": 32.0})
            for q_num in (1, 2, 3, 4)
        ]
        snap_multi = aggregate_pit_ttm_fundamentals(
            prior_qs + [q1, q2, q3, fy, fy_restated],
            date(2021, 6, 20),
            include_synthetic=True,
        )
        assert snap_multi.is_annual_fallback is True
        assert snap_multi.pnl_method == "annual_fallback"
        assert snap_multi.revenue_ttm == pytest.approx(600.0)
        assert snap_multi.net_profit_ttm == pytest.approx(50.0)

    def test_semi_annual_q2_rolling_ocf_and_never_sums_raw_eps(self):
        fy_prev = FundamentalRecord(1, 2020, None, 1, True, False, True, date(2020, 3, 31), datetime(2020, 5, 15, 10, 0, tzinfo=UTC), {"operating_cash_flow": 400.0, "free_cash_flow": 250.0, "revenue": 1000.0, "net_profit": 100.0, "eps": 20.0})
        q2_prev = FundamentalRecord(1, 2020, 2, 1, True, False, True, date(2019, 9, 30), datetime(2019, 11, 5, 10, 0, tzinfo=UTC), {"operating_cash_flow": 180.0, "free_cash_flow": 110.0, "revenue": 240.0, "net_profit": 24.0, "eps": 5.0})
        q2_curr = FundamentalRecord(1, 2021, 2, 1, True, False, True, date(2020, 9, 30), datetime(2020, 11, 5, 10, 0, tzinfo=UTC), {"operating_cash_flow": 210.0, "free_cash_flow": 140.0, "revenue": 260.0, "net_profit": 30.0, "eps": 3.0})
        snap = aggregate_pit_ttm_fundamentals([fy_prev, q2_prev, q2_curr], date(2020, 12, 1), include_synthetic=True)
        assert snap.cf_method == "rolling_semi_annual"
        # H1_curr (210) + H2_prev (400 - 180 = 220) = 430
        assert snap.operating_cash_flow_ttm == pytest.approx(430.0)
        assert snap.free_cash_flow_ttm == pytest.approx(140.0 + (250.0 - 110.0))
        # Ensure snapshot has NO eps_ttm summation field
        assert not hasattr(snap, "eps_ttm")


# ═══════════════════════════════════════════════════════════════════════════════
# 5. Corporate Actions Clean Slicing, Forward Returns & Precedence Tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestCorporateActionsAndForwardReturns:
    def test_split_before_dividend_and_same_day_split_dividend_exact(self):
        bundle, sessions = build_stage14_level1_synthetic_bundle(mode="pure_noise", seed=77, n_sessions=760)
        ds = bundle.dataset

        # Check instrument 1 across split at t_s -> dividend at t_s + 3:
        # Compare causal return against raw prices verifying 2x post-split dividend scaling
        s_idx = int(760 * 0.45)  # split_idx_1
        sig_idx = s_idx - 2      # entry open at s_idx - 1 -> exit covers split + 3d later div
        obs = compute_forward_return_for_instrument(
            ds,
            1,
            sessions=sessions,
            idx_t=sig_idx,
            horizon_sessions=8,
            exit_convention="next_open_to_next_open",
            include_synthetic=True,
        )
        assert obs.status == "OK" and obs.return_tot is not None
        p_open_entry = ds.bars_by_instrument[1][sessions[sig_idx + 1]].open
        p_open_exit = ds.bars_by_instrument[1][sessions[sig_idx + 9]].open
        # 2:1 split at s_idx multiplies share count 1 -> 2 before dividend at s_idx + 3 (6.5 INR/post-split share => 13.0)
        expected = float(((Decimal("2") * p_open_exit) + (Decimal("2") * Decimal("6.5000"))) / p_open_entry - Decimal("1"))
        assert obs.return_tot == pytest.approx(expected, rel=1e-12, abs=1e-12)

        # Check instrument 2 same-day split + dividend: dividend receives PRE-SPLIT 1x share count
        sd_idx = int(760 * 0.65)
        obs2 = compute_forward_return_for_instrument(
            ds,
            2,
            sessions=sessions,
            idx_t=sd_idx - 2,
            horizon_sessions=5,
            exit_convention="next_open_to_next_open",
            include_synthetic=True,
        )
        assert obs2.status == "OK" and obs2.return_tot is not None
        p2_in = ds.bars_by_instrument[2][sessions[sd_idx - 1]].open
        p2_out = ds.bars_by_instrument[2][sessions[sd_idx + 4]].open
        expected2 = float(((Decimal("2") * p2_out) + (Decimal("1") * Decimal("8.0000"))) / p2_in - Decimal("1"))
        assert obs2.return_tot == pytest.approx(expected2, rel=1e-12, abs=1e-12)

    def test_rights_slice_and_first_bar_dividend_guard_without_crash(self):
        bundle, sessions = build_stage14_level1_synthetic_bundle(mode="pure_noise", seed=78, n_sessions=760)
        ds = bundle.dataset
        # Instrument 35 has RIGHTS at idx=rights_idx and a dividend on rights_idx + 1 (first post-slice bar)
        r_idx = int(760 * 0.55)
        eval_d = sessions[r_idx + 30]
        raw_df = pd.DataFrame(
            [
                {
                    "instrument_id": 35,
                    "date": d,
                    "open": float(b.open),
                    "high": float(b.high),
                    "low": float(b.low),
                    "close": float(b.close),
                    "volume": int(b.volume),
                    "is_suspended": b.is_suspended,
                    "is_synthetic": True,
                    "source": b.source,
                }
                for d, b in sorted(ds.bars_by_instrument[35].items())
                if d <= eval_d
            ]
        )
        res = adjust_ohlcv_clean_slice_as_of(
            raw_df,
            ds.corporate_actions_by_instrument[35],
            evaluation_date=eval_d,
            mode="total_return",
            include_synthetic=True,
            lookback_bars_needed=22,
            lookback_start_date=sessions[r_idx + 8],
        )
        assert res.quarantined_window is False
        assert res.sliced_from_date == sessions[r_idx + 1]
        assert len(res.adjusted_df) == 30
        assert any("Excluded 1 same-day dividend(s)" in w for w in res.warnings)

    def test_missingness_precedence_deterministic_order(self):
        # Verify exact priority order 4 -> 5 -> 6 -> 7 -> 1 -> 2 -> 3
        assert resolve_highest_precedence_reason(
            [MissingReason.INVALID_DENOMINATOR, MissingReason.INELIGIBLE_SECURITY]
        ) == MissingReason.INELIGIBLE_SECURITY
        assert resolve_highest_precedence_reason(
            [MissingReason.MISSING_SOURCE_DATA, MissingReason.SUSPENDED_OR_ILLIQUID]
        ) == MissingReason.SUSPENDED_OR_ILLIQUID
        assert resolve_highest_precedence_reason(
            [MissingReason.INSUFFICIENT_PIT_AVAILABILITY, MissingReason.UNSUPPORTED_ACCOUNTING]
        ) == MissingReason.UNSUPPORTED_ACCOUNTING
        assert list(MISSING_REASON_PRECEDENCE) == [
            MissingReason.INELIGIBLE_SECURITY,
            MissingReason.SUSPENDED_OR_ILLIQUID,
            MissingReason.UNSUPPORTED_ACCOUNTING,
            MissingReason.INSUFFICIENT_PIT_AVAILABILITY,
            MissingReason.MISSING_SOURCE_DATA,
            MissingReason.INSUFFICIENT_HISTORY,
            MissingReason.INVALID_DENOMINATOR,
        ]


# ═══════════════════════════════════════════════════════════════════════════════
# 6. Cross-Sectional Processing & End-to-End Level-1 Expanded Fixture Pipeline
# ═══════════════════════════════════════════════════════════════════════════════


class TestCrossSectionProcessorAndFullL1Pipeline:
    def test_processor_zero_variance_breadth_ties_and_immutability(self):
        d0 = date(2022, 1, 10)
        # 1. Zero variance rejected cleanly
        raw_flat = {i: 1.5 for i in range(1, 26)}
        proc_flat = process_cross_section_date(
            trading_date=d0,
            factor_code="qual_piotroski",
            raw_by_instrument=raw_flat,
            missing_reason_by_instrument={},
            sectors_by_instrument={i: "IT" for i in range(1, 26)},
            n_master=25,
            n_eligible=25,
        )
        assert proc_flat.zero_variance is True
        assert "ZERO_VARIANCE" in proc_flat.warnings
        assert proc_flat.uniform_ranks == {}

        # 2. Discrete tie-safe Piotroski with 30 stocks & 5 sectors (raw input never mutated)
        raw_disc = {i: float((i % 5) * 20) for i in range(1, 31)}
        orig_copy = dict(raw_disc)
        secs = {i: ["IT", "Fin", "Health", "Ind", "Energy"][i % 5] for i in range(1, 31)}
        proc = process_cross_section_date(
            trading_date=d0,
            factor_code="qual_piotroski",
            raw_by_instrument=raw_disc,
            missing_reason_by_instrument={},
            sectors_by_instrument=secs,
            n_master=30,
            n_eligible=30,
            neutralization_mode="sector_if_ge5",
        )
        assert raw_disc == orig_copy
        assert proc.zero_variance is False
        assert proc.low_breadth_ic is False
        assert proc.low_breadth_quintile is False
        assert "TIES_PRESENT" in proc.warnings
        assert all(0.0 < v < 1.0 for v in proc.uniform_ranks.values())
        assert all(1 <= q <= 5 for q in proc.quintile_buckets.values())

    def test_expanded_36x1008_panel_pit_truncation_invariance_delistings_and_replay(self):
        bundle, sessions = build_stage14_level1_synthetic_bundle(mode="planted_alpha", seed=1402, n_sessions=1008)
        start_d = sessions[320]
        end_d = sessions[860]
        codes = (
            "mom_12_1",
            "mom_sector_rel",
            "val_ep_ttm",
            "val_bm_pit",
            "val_fcfp_ttm",
            "qual_roe_ttm",
            "qual_roce",
            "qual_gp_ta",
            "qual_accruals",
            "qual_piotroski",
            "low_vol_60d",
            "rev_1m",
            "liq_amihud",
            "size_ln_mcap",
            "inv_asset_growth",
            "beta_252d",
            "div_yield_ttm",
        )
        cfg = PITPanelConfig(
            start_date=start_d,
            end_date=end_d,
            factor_codes=codes,
            horizons=(20,),
            universe=UniverseSpec(mode="index_constituents", index_name="SYNTH_NIFTY_36", include_synthetic=True),
            neutralization_mode="sector_if_ge5",
            require_explicit_inr_unit=True,
        )
        builder = PITPanelBuilder()
        panel_full = builder.build(bundle, cfg)
        panel_replay = builder.build(bundle, cfg)

        # 1. Deterministic replay & strict Level-1 synthetic provenance cap
        assert panel_full.reproducibility_hash == panel_replay.reproducibility_hash
        assert panel_full.is_synthetic is True
        assert panel_full.is_official_feed is False
        assert panel_full.provenance_tier == "synthetic"
        assert panel_full.epistemic_cap == "L1_TECHNICAL"
        assert "SYNTHETIC_RESEARCH_DATA" in panel_full.warnings
        assert "PRI_VS_TRI_NOTE" in panel_full.warnings

        # 2. Financial Services exclusion verification (`6` Financial stocks in 36-stock fixture)
        sample_d = sessions[450]
        fin_iids = [iid for iid, m in bundle.dataset.instruments.items() if m.sector == "Financial Services"]
        assert len(fin_iids) == 6
        assert panel_full.missing_summary_by_factor["qual_roce"][MissingReason.UNSUPPORTED_ACCOUNTING.value] > 0
        assert panel_full.missing_summary_by_factor["val_fcfp_ttm"][MissingReason.UNSUPPORTED_ACCOUNTING.value] > 0

        # 3. Genuine 0.0 FCF/dividend preservation & negative TE rejection in qual_roe_ttm
        # iid=9 has free_cash_flow == 0.0 -> val_fcfp_ttm == 0.0 (NOT missing!)
        assert panel_full.raw_factors["val_fcfp_ttm"][sample_d][9] == pytest.approx(0.0)
        # iid=23 odd stock in 4..29 with zero dividends -> div_yield_ttm == 0.0 (NOT NaN!)
        assert panel_full.raw_factors["div_yield_ttm"][sample_d][23] == pytest.approx(0.0)
        # iid=15 had TE < 0 in FY2021 -> excluded from qual_roe_ttm post-publication
        assert panel_full.raw_factors["qual_roe_ttm"][sessions[700]][15] is None

        # 4. Delisting & RIGHTS/MERGER quarantine ledger integrity
        dsum = panel_full.delisting_summary_by_horizon[20]
        assert dsum.forced_delistings_count > 0
        assert dsum.unresolved_delistings_count > 0
        assert dsum.quarantined_action_count > 0
        assert len(dsum.unresolved_exposures) > 0
        # Every unresolved delisting has None in baseline observed return_tot and -1.0 in stress ledger
        for d_k, stress_m in panel_full.stress_minus_100_returns[20].items():
            for iid_s, s_val in stress_m.items():
                assert s_val == -1.0
                obs = panel_full.forward_returns[20][d_k][iid_s]
                assert obs.return_tot is None

        # 5. CRITICAL PIT CANARY TEST: Future-Truncation Invariance at arbitrary midpoint t*
        t_cut = sessions[650]
        trunc_ds = replace(
            bundle.dataset,
            bars_by_instrument={
                iid: {d: b for d, b in bmap.items() if d <= t_cut}
                for iid, bmap in bundle.dataset.bars_by_instrument.items()
            },
            corporate_actions_by_instrument={
                iid: [a for a in alist if a.ex_date <= t_cut]
                for iid, alist in bundle.dataset.corporate_actions_by_instrument.items()
            },
            benchmark_bars={d: b for d, b in bundle.dataset.benchmark_bars.items() if d <= t_cut},
            fundamentals_by_instrument={
                iid: [f for f in flist if f.published_at is not None and f.published_at.date() <= t_cut]
                for iid, flist in bundle.dataset.fundamentals_by_instrument.items()
            },
            market_caps_by_instrument={
                iid: [m for m in mlist if m.trading_date <= t_cut]
                for iid, mlist in bundle.dataset.market_caps_by_instrument.items()
            },
        )
        trunc_bundle = replace(
            bundle,
            dataset=trunc_ds,
            bar_liquidity_by_instrument={
                iid: {d: lr for d, lr in lmap.items() if d <= t_cut}
                for iid, lmap in bundle.bar_liquidity_by_instrument.items()
            },
        )
        cfg_trunc = replace(cfg, end_date=t_cut)
        panel_trunc = builder.build(trunc_bundle, cfg_trunc)

        for code in codes:
            for d in panel_trunc.evaluation_dates:
                # Signal-time factors at d <= t_cut MUST be bit-identical despite zero future data > t_cut
                for iid in panel_trunc.raw_factors[code][d]:
                    v_full = panel_full.raw_factors[code][d][iid]
                    v_tr = panel_trunc.raw_factors[code][d][iid]
                    if v_full is None:
                        assert v_tr is None, f"Leakage diff for {code} {d} iid={iid}: None vs {v_tr}"
                    else:
                        assert v_tr == pytest.approx(v_full, rel=1e-12, abs=1e-12), f"Leakage diff for {code} {d} iid={iid}"
                assert panel_trunc.processed_factors[code][d].uniform_ranks == pytest.approx(
                    panel_full.processed_factors[code][d].uniform_ranks, rel=1e-12, abs=1e-12
                )

    def test_pure_noise_synthetic_panel_executes_cleanly_with_negative_eps_preserved(self):
        bundle_noise, sessions = build_stage14_level1_synthetic_bundle(mode="pure_noise", seed=999, n_sessions=760)
        cfg = PITPanelConfig(
            start_date=sessions[320],
            end_date=sessions[420],
            factor_codes=("val_ep_ttm", "val_bm_pit", "qual_roe_ttm", "low_vol_60d", "rev_5d"),
            horizons=(20,),
            universe=UniverseSpec(mode="all_eligible", include_synthetic=True),
            neutralization_mode="sector_and_size_ols",
        )
        panel = PITPanelBuilder().build(bundle_noise, cfg)
        assert panel.epistemic_cap == "L1_TECHNICAL"
        # Negative-earnings loss maker (iid=14) must retain finite negative val_ep_ttm rather than being dropped
        ep_val = panel.raw_factors["val_ep_ttm"][sessions[380]].get(14)
        assert ep_val is not None and math.isfinite(ep_val) and ep_val < 0.0

    def test_end_to_end_precedence_rights_unpublished_financials_and_age_specs(self):
        assert get_factor_spec("qual_piotroski").spec.max_fundamental_age_sessions == 320
        assert get_factor_spec("inv_asset_growth").spec.max_fundamental_age_sessions == 320

        bundle, sessions = build_stage14_level1_synthetic_bundle(mode="pure_noise", seed=78, n_sessions=760)
        r_idx = int(760 * 0.55)
        eval_d = sessions[r_idx + 5]
        # 5 sessions after iid=35 RIGHTS: mom_12_1 MUST classify UNSUPPORTED_ACCOUNTING (6), never INSUFFICIENT_HISTORY (2)
        cfg_r = PITPanelConfig(
            start_date=eval_d,
            end_date=eval_d,
            factor_codes=("mom_12_1", "val_ep_ttm"),
            horizons=(20,),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=tuple(range(1, 37)), include_synthetic=True),
        )
        p_r = PITPanelBuilder().build(bundle, cfg_r)
        assert p_r.missing_summary_by_factor["mom_12_1"][MissingReason.UNSUPPORTED_ACCOUNTING.value] >= 1
        assert p_r.missing_summary_by_factor["mom_12_1"][MissingReason.INSUFFICIENT_HISTORY.value] == 0
        # val_ep_ttm (adjustment_mode="none") evaluates iid=35 cleanly instead of false INSUFFICIENT_HISTORY!
        assert p_r.missing_summary_by_factor["val_ep_ttm"][MissingReason.INSUFFICIENT_HISTORY.value] == 0
        assert p_r.raw_factors["val_ep_ttm"][eval_d][35] is not None

        # Post-15:30 IST unpublished filing -> INSUFFICIENT_PIT_AVAILABILITY (7) beating MISSING_SOURCE_DATA (1)
        as_of = date(2022, 5, 20)
        raw_bars = {
            date(2022, 5, 20) - timedelta(days=k): PriceBar(
                instrument_id=1,
                trading_date=date(2022, 5, 20) - timedelta(days=k),
                open=Decimal("100"),
                high=Decimal("102"),
                low=Decimal("99"),
                close=Decimal("101"),
                volume=25_000,
                is_suspended=False,
                is_synthetic=True,
                source="s",
            )
            for k in range(25)
        }
        dates_s = sorted(raw_bars.keys())
        df_px = pd.DataFrame([{"date": d, "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "volume": 25_000} for d in dates_s])
        clean_res = adjust_ohlcv_clean_slice_as_of(df_px, (), evaluation_date=as_of, mode="total_return", include_synthetic=True)
        liq_ok = evaluate_upstream_liquidity_gate(clean_bars_df=clean_res.adjusted_df, raw_bars_by_date=raw_bars, bar_liquidity_by_date=None, as_of_date=as_of, min_adv_20=1000.0)
        assert liq_ok.passed is True
        mc_list = [
            MarketCapRecord(
                instrument_id=1,
                trading_date=as_of,
                shares_outstanding=100_000,
                market_cap_inr=Decimal("10000000"),
                is_synthetic=True,
                source="s",
            )
        ]
        unpub_f = FundamentalRecord(
            1, 2022, None, 1, True, False, True, date(2022, 3, 31),
            datetime(2022, 5, 20, 15, 30, tzinfo=_IST).astimezone(UTC),
            {"net_profit": 100.0, "monetary_unit": "INR"},
        )
        snap_unpub = aggregate_pit_ttm_fundamentals([unpub_f], as_of, include_synthetic=True)
        res_ep = compute_atomic_factor_for_instrument(
            instrument_id=1, factor_code="val_ep_ttm", as_of_date=as_of, listed_date=date(2015, 1, 1),
            eligible_in_universe=True, liquidity_gate=liq_ok, clean_tr_slice=clean_res, clean_split_slice=clean_res,
            raw_bars_by_date=raw_bars, bar_liquidity_by_date=None, actions=(), market_caps=mc_list,
            fund_snapshot=snap_unpub, causal_beta=None, include_synthetic=True,
        )
        assert res_ep.missing_reason == MissingReason.INSUFFICIENT_PIT_AVAILABILITY

        # Short-history IPO (<20 bars) + Financial Services -> UNSUPPORTED_ACCOUNTING (6) beats INSUFFICIENT_HISTORY (2)
        short_dates = dates_s[-5:]
        short_bars = {d: raw_bars[d] for d in short_dates}
        df_short = df_px.tail(5).reset_index(drop=True)
        short_slice = adjust_ohlcv_clean_slice_as_of(df_short, (), evaluation_date=as_of, mode="total_return", include_synthetic=True)
        liq_short = evaluate_upstream_liquidity_gate(clean_bars_df=short_slice.adjusted_df, raw_bars_by_date=short_bars, bar_liquidity_by_date=None, as_of_date=as_of, min_adv_20=1000.0)
        assert liq_short.missing_reason == MissingReason.INSUFFICIENT_HISTORY
        snap_fin = aggregate_pit_ttm_fundamentals([], as_of, sector="Financial Services", include_synthetic=True)
        res_fin = compute_atomic_factor_for_instrument(
            instrument_id=1, factor_code="qual_roce", as_of_date=as_of, listed_date=date(2022, 5, 1),
            eligible_in_universe=True, liquidity_gate=liq_short, clean_tr_slice=short_slice, clean_split_slice=short_slice,
            raw_bars_by_date=short_bars, bar_liquidity_by_date=None, actions=(), market_caps=mc_list,
            fund_snapshot=snap_fin, causal_beta=None, include_synthetic=True,
        )
        assert res_fin.missing_reason == MissingReason.UNSUPPORTED_ACCOUNTING

    def test_panel_age_override_ols_stale_mcap_and_slice_cache_exactness(self):
        from backend.app.research.panel import _CausalCleanSliceCache

        bundle, sessions = build_stage14_level1_synthetic_bundle(mode="planted_alpha", seed=88, n_sessions=760)
        ds = bundle.dataset
        # Verify _CausalCleanSliceCache matches fresh adjust_ohlcv_clean_slice_as_of across split/dividend/RIGHTS
        sorted_bd = {iid: sorted(ds.bars_by_instrument[iid].keys()) for iid in (1, 2, 35)}
        sorted_b = {iid: [ds.bars_by_instrument[iid][d] for d in sorted_bd[iid]] for iid in (1, 2, 35)}
        sorted_a = {iid: tuple(sorted(ds.corporate_actions_by_instrument[iid], key=lambda a: a.ex_date)) for iid in (1, 2, 35)}
        s_map = {d: i for i, d in enumerate(sessions)}
        cache = _CausalCleanSliceCache(
            sorted_bar_dates=sorted_bd, sorted_bars=sorted_b, raw_bars_by_iid=ds.bars_by_instrument,
            session_idx_map=s_map, sorted_actions=sorted_a, include_synthetic=True,
        )
        r_idx_88 = int(760 * 0.55)
        for d_idx in (225, r_idx_88 + 5, 500):
            eval_d = sessions[d_idx]
            for iid in (1, 2, 35):
                c_out = cache.get_clean_buffers(iid, as_of_date=eval_d, mode="total_return")
                assert not c_out.buffers.closes.flags.writeable
                raw_rows = [
                    {
                        "instrument_id": iid, "date": b.trading_date, "open": float(b.open), "high": float(b.high),
                        "low": float(b.low), "close": float(b.close), "volume": int(b.volume),
                        "is_suspended": b.is_suspended, "is_synthetic": True, "source": b.source,
                    }
                    for b in sorted_b[iid] if b.trading_date <= eval_d
                ]
                fresh = adjust_ohlcv_clean_slice_as_of(
                    pd.DataFrame(raw_rows), [a for a in sorted_a[iid] if a.ex_date <= eval_d],
                    evaluation_date=eval_d, mode="total_return", include_synthetic=True,
                )
                assert list(c_out.buffers.dates) == fresh.adjusted_df["date"].tolist()
                np.testing.assert_allclose(c_out.buffers.closes, fresh.adjusted_df["close"].to_numpy(dtype=np.float64), rtol=1e-12, atol=1e-12)

        # Verify OLS stale MCap gating (> 5 sessions stale excluded from OLS!) & max_fundamental_age_override=5
        eval_end = sessions[380]  # 2020-06-18 (~20 sessions after 2020-05-20 FY filing)
        stale_cutoff = sessions[360]  # 20 sessions old (> 5 session MCap limit)
        stale_ds = replace(
            ds,
            market_caps_by_instrument={
                iid: [m for m in mlist if m.trading_date <= stale_cutoff]
                for iid, mlist in ds.market_caps_by_instrument.items()
            },
        )
        stale_bundle = replace(bundle, dataset=stale_ds)
        cfg_ols = PITPanelConfig(
            start_date=eval_end,
            end_date=eval_end,
            factor_codes=("qual_gp_ta",),
            horizons=(20,),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=tuple(range(1, 31)), include_synthetic=True),
            neutralization_mode="sector_and_size_ols",
        )
        panel_stale = PITPanelBuilder().build(stale_bundle, cfg_ols)
        proc = panel_stale.processed_factors["qual_gp_ta"][eval_end]
        assert proc.n_valid >= 20
        assert proc.ols_neutral_applied is False
        assert "INSUFFICIENT_DOF_OLS" in proc.warnings

        # max_fundamental_age_override=5 rejects >5-session old filings on qual_gp_ta
        panel_override = PITPanelBuilder().build(
            bundle,
            replace(cfg_ols, max_fundamental_age_override=5),
        )
        assert (
            panel_override.missing_summary_by_factor["qual_gp_ta"][MissingReason.INSUFFICIENT_PIT_AVAILABILITY.value]
            >= 20
        )

    def test_ws2_low_and_informational_remediations(self):
        from backend.app.backtesting.types import CorporateActionEvent
        from backend.app.data.ingestion.batches import _NON_INR_HEADER_HINT_RE
        from backend.app.database.models.market_data import CorporateActionType
        from backend.app.research.factors import _check_fund_component_readiness

        as_of = date(2022, 6, 20)

        # Low #1: _check_fund_component_readiness must scan all ages (stale 7 > 1) and
        # classify MISSING_SOURCE_DATA (1) ahead of INSUFFICIENT_HISTORY (2).
        snap_stale_second = aggregate_pit_ttm_fundamentals([], as_of, include_synthetic=True)
        snap_stale_second = replace(snap_stale_second, has_any_filings=True, has_pit_excluded_filings=False)
        assert (
            _check_fund_component_readiness(
                snap_stale_second,
                ages=(None, 300),
                required_values=(None,),
                max_age=260,
                prior_year_values=(None,),
            )
            == MissingReason.INSUFFICIENT_PIT_AVAILABILITY
        )
        assert (
            _check_fund_component_readiness(
                snap_stale_second,
                ages=(20,),
                required_values=(None,),
                max_age=260,
                prior_year_values=(None,),
            )
            == MissingReason.MISSING_SOURCE_DATA
        )
        assert (
            _check_fund_component_readiness(
                snap_stale_second,
                ages=(20,),
                required_values=(100.0,),
                max_age=260,
                prior_year_values=(None,),
            )
            == MissingReason.INSUFFICIENT_HISTORY
        )

        # Low #2: beta_252d quarantine window respects lookback_sessions=252 (> min_history_bars=121).
        bundle, sessions = build_stage14_level1_synthetic_bundle(mode="pure_noise", seed=91, n_sessions=760)
        t_eval = sessions[350]
        rights_date = sessions[150]  # 200 sessions back: inside 252d beta window, outside 120d window!
        actions_mod = dict(bundle.dataset.corporate_actions_by_instrument)
        actions_mod[2] = list(actions_mod[2]) + [
            CorporateActionEvent(
                instrument_id=2,
                action_type=CorporateActionType.RIGHTS.value,
                ex_date=rights_date,
                ratio_numerator=Decimal("1"),
                ratio_denominator=Decimal("5"),
                cash_amount=None,
                is_synthetic=True,
                source="rights_test",
            )
        ]
        ds_beta_q = replace(bundle.dataset, corporate_actions_by_instrument=actions_mod)
        bundle_beta_q = replace(bundle, dataset=ds_beta_q)
        panel_bq = PITPanelBuilder().build(
            bundle_beta_q,
            PITPanelConfig(
                start_date=t_eval,
                end_date=t_eval,
                factor_codes=("beta_252d",),
                horizons=(20,),
                universe=UniverseSpec(
                    mode="explicit_instruments",
                    instrument_ids=tuple(range(1, 31)),
                    include_synthetic=True,
                ),
            ),
        )
        assert panel_bq.raw_factors["beta_252d"][t_eval][2] is None
        assert panel_bq.missing_summary_by_factor["beta_252d"][MissingReason.UNSUPPORTED_ACCOUNTING.value] >= 1

        # Low #3: Multi-year skipped_q4_fys — complete explicit FY2022 Q1..Q4 cleanly supersedes
        # an earlier FY2021 restated annual fallback without waiting for FY2022 annual.
        fy21_q = [
            FundamentalRecord(1, 2021, qn, 1, True, False, True, date(2020 if qn < 4 else 2021, {1: 6, 2: 9, 3: 12, 4: 3}[qn], {1: 30, 2: 30, 3: 31, 4: 31}[qn]), datetime(2021, 4, 15, 10, 0, tzinfo=UTC), {"revenue": 250.0, "net_profit": 25.0})
            for qn in (1, 2, 3)
        ]
        fy21_restated = FundamentalRecord(
            1, 2021, None, 2, True, True, True, date(2021, 3, 31),
            datetime(2021, 6, 5, 10, 0, tzinfo=UTC), {"revenue": 600.0, "net_profit": 50.0},
        )
        fy22_q_all = [
            FundamentalRecord(1, 2022, qn, 1, True, False, True, date(2021 if qn < 4 else 2022, {1: 6, 2: 9, 3: 12, 4: 3}[qn], {1: 30, 2: 30, 3: 31, 4: 31}[qn]), datetime(2022, 5, 10, 10, 0, tzinfo=UTC), {"revenue": 300.0, "net_profit": 30.0})
            for qn in (1, 2, 3, 4)
        ]
        snap_next_fy = aggregate_pit_ttm_fundamentals(
            fy21_q + [fy21_restated] + fy22_q_all,
            date(2022, 6, 1),
            include_synthetic=True,
        )
        assert snap_next_fy.is_annual_fallback is False
        assert snap_next_fy.pnl_method == "quarterly_ttm"
        assert snap_next_fy.revenue_ttm == pytest.approx(1200.0)

        # Low #4: qual_piotroski NULL-prior (INSUFFICIENT_PIT_AVAILABILITY 7) vs fresh <5 criteria (MISSING_SOURCE_DATA 1)
        raw_bars_25 = {
            date(2022, 6, 20) - timedelta(days=k): PriceBar(
                instrument_id=1,
                trading_date=date(2022, 6, 20) - timedelta(days=k),
                open=Decimal("100"),
                high=Decimal("102"),
                low=Decimal("99"),
                close=Decimal("101"),
                volume=25_000,
                is_suspended=False,
                is_synthetic=True,
                source="s",
            )
            for k in range(25)
        }
        df_25 = pd.DataFrame([{"date": d, "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "volume": 25_000} for d in sorted(raw_bars_25)])
        sl_25 = adjust_ohlcv_clean_slice_as_of(df_25, (), evaluation_date=as_of, mode="total_return", include_synthetic=True)
        liq_25 = evaluate_upstream_liquidity_gate(clean_bars_df=sl_25.adjusted_df, raw_bars_by_date=raw_bars_25, bar_liquidity_by_date=None, as_of_date=as_of, min_adv_20=1000.0)
        assert liq_25.passed is True
        mc_25 = [
            MarketCapRecord(
                instrument_id=1,
                trading_date=as_of,
                shares_outstanding=100_000,
                market_cap_inr=Decimal("10000000"),
                is_synthetic=True,
                source="s",
            )
        ]
        fy22_fresh = FundamentalRecord(
            1, 2022, None, 1, True, False, True, date(2022, 3, 31),
            datetime(2022, 5, 10, 10, 0, tzinfo=UTC),
            {"total_assets": 1000.0, "total_equity": 600.0, "monetary_unit": "INR"},
        )
        fy21_null_pub = FundamentalRecord(
            1, 2021, None, 1, True, False, True, date(2021, 3, 31),
            None,
            {"total_assets": 900.0, "total_equity": 500.0, "monetary_unit": "INR"},
        )
        snap_null_prior = aggregate_pit_ttm_fundamentals([fy22_fresh, fy21_null_pub], as_of, include_synthetic=True)
        res_null_prior = compute_atomic_factor_for_instrument(
            instrument_id=1, factor_code="qual_piotroski", as_of_date=as_of, listed_date=date(2015, 1, 1),
            eligible_in_universe=True, liquidity_gate=liq_25, clean_tr_slice=sl_25, clean_split_slice=sl_25,
            raw_bars_by_date=raw_bars_25, bar_liquidity_by_date=None, actions=(), market_caps=mc_25,
            fund_snapshot=snap_null_prior, causal_beta=None, include_synthetic=True,
        )
        assert res_null_prior.missing_reason == MissingReason.INSUFFICIENT_PIT_AVAILABILITY

        fy21_sparse = replace(fy21_null_pub, published_at=datetime(2021, 5, 10, 10, 0, tzinfo=UTC), metrics={"total_assets": 900.0, "monetary_unit": "INR"})
        snap_sparse = aggregate_pit_ttm_fundamentals([fy22_fresh, fy21_sparse], as_of, include_synthetic=True)
        assert snap_sparse.piotroski_evaluable_criteria < 5
        res_sparse = compute_atomic_factor_for_instrument(
            instrument_id=1, factor_code="qual_piotroski", as_of_date=as_of, listed_date=date(2015, 1, 1),
            eligible_in_universe=True, liquidity_gate=liq_25, clean_tr_slice=sl_25, clean_split_slice=sl_25,
            raw_bars_by_date=raw_bars_25, bar_liquidity_by_date=None, actions=(), market_caps=mc_25,
            fund_snapshot=snap_sparse, causal_beta=None, include_synthetic=True,
        )
        assert res_sparse.missing_reason == MissingReason.MISSING_SOURCE_DATA

        # Low #5 & Info #1..#3: quoted inline secrets, lacs/crs headers, full config hash sensitivity,
        # and bar_t synthetic defense-in-depth inside evaluate_upstream_liquidity_gate.
        scrubbed = sanitize_batch_metadata({
            "msg": 'failed with secret_key="QUOTED_XYZ" and {"api_token": "JSON_SECRET"} while healthy=1'
        })
        assert "QUOTED_XYZ" not in scrubbed["msg"]
        assert "JSON_SECRET" not in scrubbed["msg"]
        assert "healthy=1" in scrubbed["msg"]
        assert _NON_INR_HEADER_HINT_RE.search("revenue_in_crs")
        assert _NON_INR_HEADER_HINT_RE.search("ebitda_lacs")

        base_cfg = PITPanelConfig(
            start_date=sessions[350],
            end_date=sessions[350],
            factor_codes=("val_ep_ttm",),
            horizons=(20,),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=tuple(range(1, 31)), include_synthetic=True),
            min_adv_20=10_000.0,
            max_fundamental_age_override=None,
        )
        p_a = PITPanelBuilder().build(bundle, base_cfg)
        p_b = PITPanelBuilder().build(bundle, replace(base_cfg, max_fundamental_age_override=50))
        p_c = PITPanelBuilder().build(bundle, replace(base_cfg, min_adv_20=25_000.0))
        assert p_a.reproducibility_hash != p_b.reproducibility_hash
        assert p_a.reproducibility_hash != p_c.reproducibility_hash

        liq_synth_blocked = evaluate_upstream_liquidity_gate(
            clean_bars_df=sl_25.adjusted_df,
            raw_bars_by_date=raw_bars_25,
            bar_liquidity_by_date=None,
            as_of_date=as_of,
            include_synthetic=False,
        )
        assert liq_synth_blocked.passed is False
        assert liq_synth_blocked.missing_reason == MissingReason.SUSPENDED_OR_ILLIQUID

        # Future-period filing (period_end_date > as_of_date) must NOT mark has_any_filings=True
        # or change qual_piotroski missingness from MISSING_SOURCE_DATA to INSUFFICIENT_HISTORY!
        future_fy23 = FundamentalRecord(
            1,
            2023,
            None,
            1,
            True,
            False,
            True,
            date(2023, 3, 31),
            datetime(2023, 5, 10, 10, 0, tzinfo=UTC),
            {"total_assets": 1200.0, "total_equity": 700.0, "monetary_unit": "INR"},
        )
        snap_no_filings = aggregate_pit_ttm_fundamentals([], as_of, include_synthetic=True)
        snap_with_future = aggregate_pit_ttm_fundamentals([future_fy23], as_of, include_synthetic=True)
        assert snap_no_filings.has_any_filings is False
        assert snap_with_future.has_any_filings is False
        res_empty_f = compute_atomic_factor_for_instrument(
            instrument_id=1, factor_code="qual_piotroski", as_of_date=as_of, listed_date=date(2015, 1, 1),
            eligible_in_universe=True, liquidity_gate=liq_25, clean_tr_slice=sl_25, clean_split_slice=sl_25,
            raw_bars_by_date=raw_bars_25, bar_liquidity_by_date=None, actions=(), market_caps=mc_25,
            fund_snapshot=snap_no_filings, causal_beta=None, include_synthetic=True,
        )
        res_future_f = compute_atomic_factor_for_instrument(
            instrument_id=1, factor_code="qual_piotroski", as_of_date=as_of, listed_date=date(2015, 1, 1),
            eligible_in_universe=True, liquidity_gate=liq_25, clean_tr_slice=sl_25, clean_split_slice=sl_25,
            raw_bars_by_date=raw_bars_25, bar_liquidity_by_date=None, actions=(), market_caps=mc_25,
            fund_snapshot=snap_with_future, causal_beta=None, include_synthetic=True,
        )
        assert res_empty_f.missing_reason == MissingReason.MISSING_SOURCE_DATA
        assert res_future_f.missing_reason == MissingReason.MISSING_SOURCE_DATA
