"""
StockPile — Stage 0.4 Canonical AnalysisResult, Engine Adapter & API/DB Integration Tests

Covers ADR-008 schema validation, all 6 component adapters, missing/insufficient
evidence handling, partial engine failures, non-finite rejection, FastAPI route
contracts, PostgreSQL `stock_analyses` upsert/retrieval, and rollback safety on
`stockpile_test_db`.
"""
from __future__ import annotations

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import patch

import httpx
import numpy as np
import pandas as pd
import pytest
from dotenv import dotenv_values
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from backend.app.config import Environment, settings
from backend.app.core.security import create_access_token, hash_password
from backend.app.data.providers.base import MarketDataProvider, ProviderInfo
from backend.app.database.models.analysis import Decision, NewsEvent, StockAnalysis
from backend.app.database.models.fundamental import Fundamental
from backend.app.database.models.instrument import (
    Exchange,
    ExchangeListing,
    Instrument,
    MarketCapCategory,
)
from backend.app.database.models.market_data import DailyReturn, MarketIndex, MarketPrice
from backend.app.database.models.user import User
from backend.app.database.session import get_db
from backend.app.engines.contracts import (
    AnalysisResult,
    adapt_composite_result,
    adapt_fundamental_result,
    adapt_quant_result,
    adapt_risk_result,
    adapt_sentiment_result,
    adapt_technical_result,
)
from backend.app.engines.fundamental.engine import FundamentalAnalyzer
from backend.app.engines.quant.factors import MultiFactorModel
from backend.app.engines.risk.engine import PortfolioRiskReport, RiskEngine
from backend.app.engines.scoring.engine import CompositeDecision, CompositeScorer
from backend.app.engines.sentiment.engine import SentimentAnalyzer
from backend.app.engines.technical.engine import TechnicalAnalyzer
from backend.app.main import app
from backend.app.services.analysis_service import (
    AnalysisService,
    DataNotFoundError,
    _yahoo_info_to_fundamental_dict,
)


def _get_test_db_async_url() -> str | None:
    raw = os.environ.get("TEST_DATABASE_URL") or dotenv_values(".env").get("TEST_DATABASE_URL")
    if not raw:
        return None
    url = make_url(raw).set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)
    if "stockpile_test_db" not in url:
        raise RuntimeError("Refusing to run DB integration tests against non-test database")
    return url


def _make_ohlcv(n: int = 220, end_date: date | None = None, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    end = end_date or date.today()
    dates = pd.bdate_range(end=end, periods=n)
    close = 200.0 * np.cumprod(1.0 + rng.normal(0.0005, 0.012, n))
    high = close * (1.0 + rng.uniform(0.002, 0.012, n))
    low = close * (1.0 - rng.uniform(0.002, 0.012, n))
    open_ = low + rng.uniform(0.2, 0.8, n) * (high - low)
    volume = rng.integers(50_000, 300_000, n)
    return pd.DataFrame({
        "date": [d.date() for d in dates],
        "open": np.round(open_, 2),
        "high": np.round(high, 2),
        "low": np.round(low, 2),
        "close": np.round(close, 2),
        "volume": volume,
    })


def _strong_fundamentals() -> list[dict]:
    return [
        {
            "fiscal_year": 2026,
            "period_end_date": date(2026, 3, 31),
            "published_at": datetime(2026, 5, 20, 10, 0, tzinfo=UTC),
            "revenue": 50000,
            "operating_profit": 12000,
            "net_profit": 8000,
            "eps": 42.5,
            "roe": 22.0,
            "roce": 28.0,
            "pe_ratio": 18.5,
            "pb_ratio": 3.2,
            "ev_ebitda": 11.0,
            "debt_to_equity": 0.4,
            "operating_margin": 24.0,
            "free_cash_flow": 6000,
            "current_ratio": 2.1,
            "interest_coverage": 15.0,
            "dividend_yield": 1.2,
            "promoter_holding_pct": 55.0,
            "promoter_pledge_pct": 0.0,
        },
        {
            "fiscal_year": 2025,
            "period_end_date": date(2025, 3, 31),
            "published_at": datetime(2025, 5, 20, 10, 0, tzinfo=UTC),
            "revenue": 42000,
            "operating_profit": 9500,
            "net_profit": 6000,
            "eps": 32.0,
            "roe": 18.0,
            "roce": 22.0,
            "debt_to_equity": 0.6,
            "operating_margin": 20.0,
            "current_ratio": 1.8,
        },
        {
            "fiscal_year": 2024,
            "period_end_date": date(2024, 3, 31),
            "published_at": datetime(2024, 5, 20, 10, 0, tzinfo=UTC),
            "revenue": 35000,
            "net_profit": 4500,
            "eps": 25.0,
        },
    ]


class _FakeProvider(MarketDataProvider):
    def __init__(
        self,
        price_df: pd.DataFrame | None = None,
        stock_info: dict | None = None,
        fail_prices: bool = False,
    ):
        self._price_df = price_df if price_df is not None else pd.DataFrame()
        self._stock_info = stock_info
        self._fail_prices = fail_prices

    def get_provider_info(self) -> ProviderInfo:
        return ProviderInfo(name="synthetic_fixture", description="Test fixture", supported_exchanges=["NSE", "BSE"])

    def get_historical_prices(self, symbol, exchange="NSE", start_date=None, end_date=None, interval="1d"):
        if self._fail_prices:
            raise RuntimeError("Simulated provider outage")
        return self._price_df.copy()

    def get_index_data(self, index_name, start_date=None, end_date=None):
        return _make_ohlcv(220, seed=99)

    def search_instruments(self, query, exchange="NSE"):
        return []

    def get_stock_info(self, symbol, exchange="NSE"):
        return self._stock_info or {"symbol": symbol, "exchange": exchange, "error": "Unavailable"}


class TestCanonicalContractAndAdapters:
    def test_canonical_analysis_result_validation_and_invalid_values(self):
        valid = AnalysisResult(
            symbol="RELIANCE",
            component="technical",
            score=Decimal("72.5"),
            signals=[{"name": "trend", "value": "BULLISH"}],
            evidence=[{"factor": "Trend", "value": "BULLISH"}],
            warnings=[],
            data_timestamp="2026-11-27T00:00:00+00:00",
            data_coverage=0.95,
            confidence=0.82,
            methodology_version="technical-v1.0",
        )
        assert valid.score == 72.5
        assert valid.data_coverage == 0.95
        assert valid.confidence == 0.82

        for bad_kwargs in (
            {"symbol": "", "component": "technical", "score": 60.0, "methodology_version": "v1"},
            {"symbol": "TCS", "component": "technical", "methodology_version": "v1"},  # score=None w/o insufficient
            {"symbol": "TCS", "component": "technical", "score": 60.0, "data_timestamp": "not-a-timestamp", "methodology_version": "v1"},
            {"symbol": "TCS", "component": "technical", "score": float("nan"), "methodology_version": "v1"},
            {"symbol": "TCS", "component": "technical", "score": float("inf"), "methodology_version": "v1"},
            {"symbol": "TCS", "component": "technical", "score": 105.0, "methodology_version": "v1"},
            {"symbol": "TCS", "component": "technical", "score": -1.0, "methodology_version": "v1"},
            {"symbol": "TCS", "component": "technical", "score": 60.0, "data_coverage": 1.2, "methodology_version": "v1"},
            {"symbol": "TCS", "component": "technical", "score": 60.0, "data_coverage": float("nan"), "methodology_version": "v1"},
            {"symbol": "TCS", "component": "technical", "score": 60.0, "confidence": 1.5, "methodology_version": "v1"},
            {"symbol": "TCS", "component": "technical", "score": 60.0, "confidence": float("nan"), "methodology_version": "v1"},
            {
                "symbol": "TCS",
                "component": "technical",
                "score": 50.0,
                "insufficient_evidence": True,
                "methodology_version": "v1",
            },
            {
                "symbol": "TCS",
                "component": "technical",
                "score": 60.0,
                "metrics": {"rsi_14": float("nan")},
                "methodology_version": "v1",
            },
        ):
            with pytest.raises(ValidationError):
                AnalysisResult(**bad_kwargs)

    def test_adapters_map_all_six_engines_faithfully(self):
        prices = _make_ohlcv(220)
        tech_res = TechnicalAnalyzer().analyze(prices, symbol="INFY")
        tech_canon = adapt_technical_result(tech_res)
        assert tech_canon.component == "technical"
        assert tech_canon.score == tech_res.score
        assert tech_canon.insufficient_evidence is False

        fund_res = FundamentalAnalyzer().analyze(_strong_fundamentals(), symbol="INFY", sector="Information Technology")
        fund_canon = adapt_fundamental_result(fund_res)
        assert fund_canon.component == "fundamental"
        assert fund_canon.score == fund_res.score
        assert any(s["name"] == "piotroski_f_score" for s in fund_canon.signals)

        # Sentiment: empty must NOT return 50.0
        sent_empty = adapt_sentiment_result(None, symbol="INFY", items_count=0)
        assert sent_empty.score is None
        assert sent_empty.insufficient_evidence is True

        sent_raw = SentimentAnalyzer().analyze_batch(["INFY posts strong revenue growth and dividend declared"], symbol="INFY")
        sent_canon = adapt_sentiment_result(sent_raw, symbol="INFY", items_count=1)
        assert sent_canon.score is not None and sent_canon.score > 50.0
        assert sent_canon.insufficient_evidence is False

        # Quant + Risk + Composite
        q_df = pd.DataFrame([
            {"pb_ratio": 2.0, "pe_ratio": 15.0, "roe": 22.0, "return_20d": 0.08, "volatility_60d": 0.18},
            {"pb_ratio": 5.0, "pe_ratio": 35.0, "roe": 12.0, "return_20d": -0.02, "volatility_60d": 0.30},
        ], index=[101, 102])
        fs = MultiFactorModel().score(q_df)
        q_canon = adapt_quant_result("INFY", fs, row_index=101)
        assert q_canon.component == "quant"
        assert q_canon.score is not None and q_canon.score > 50.0

        risk_chk = RiskEngine().validate_trade(
            portfolio_value=5000.0,
            cash_balance=5000.0,
            entry_price=200.0,
            stop_loss=190.0,
            quantity=1,
            sector="Information Technology",
            avg_daily_volume=100_000,
        )
        risk_canon = adapt_risk_result("INFY", check_result=risk_chk)
        assert risk_canon.component == "risk"
        assert risk_canon.decision == "RISK_PASSED"
        assert risk_canon.score == 100.0

        # Portfolio-only risk report preserves insufficient_evidence, data_coverage & risk_warnings
        empty_port = PortfolioRiskReport(
            portfolio_value=0.0,
            insufficient_evidence=True,
            data_coverage=0.0,
            risk_warnings=["empty_portfolio"],
        )
        port_only_canon = adapt_risk_result("INFY", portfolio_report=empty_port)
        assert port_only_canon.score is None
        assert port_only_canon.insufficient_evidence is True
        assert port_only_canon.data_coverage == 0.0
        assert "empty_portfolio" in port_only_canon.warnings

        # Portfolio insufficient_evidence also gates combined risk output
        gated_port_canon = adapt_risk_result("INFY", check_result=risk_chk, portfolio_report=empty_port)
        assert gated_port_canon.score is None
        assert gated_port_canon.insufficient_evidence is True
        assert gated_port_canon.decision == "INSUFFICIENT_EVIDENCE"

        comp_raw = CompositeScorer().score(
            symbol="INFY",
            fundamental_score=fund_canon.score,
            technical_score=tech_canon.score,
            sentiment_score=sent_canon.score,
            quality_score=q_canon.score,
        )
        comp_canon = adapt_composite_result(comp_raw)
        assert comp_canon.component == "composite"
        assert comp_canon.decision == comp_raw.decision
        assert comp_canon.score == comp_raw.composite_score

        # Non-finite composite_score must force INSUFFICIENT_EVIDENCE
        nan_comp = adapt_composite_result(
            CompositeDecision(
                symbol="INFY",
                composite_score=float("nan"),
                decision="HOLD",
                insufficient_evidence=False,
            )
        )
        assert nan_comp.score is None
        assert nan_comp.insufficient_evidence is True
        assert nan_comp.decision == "INSUFFICIENT_EVIDENCE"

    def test_missing_evidence_and_partial_engine_failure_behavior(self):
        service = AnalysisService()
        short_prices = _make_ohlcv(25)  # < 50 bars -> technical insufficient
        bundle = service.run_engines(
            symbol="TEST",
            exchange="NSE",
            price_df=short_prices,
            financials=[],
            news_headlines=[],
        )
        assert bundle.components["technical"].score is None
        assert bundle.components["technical"].insufficient_evidence is True
        assert bundle.components["fundamental"].score is None
        assert bundle.components["fundamental"].insufficient_evidence is True
        assert bundle.components["sentiment"].score is None
        assert bundle.components["quant"].score is None
        assert bundle.decision == "INSUFFICIENT_EVIDENCE"
        assert bundle.scores["composite_score"] is None

        # Partial engine crash must NOT break analysis or fake a healthy component score
        full_prices = _make_ohlcv(220)
        with patch.object(service.tech_analyzer, "analyze", side_effect=RuntimeError("indicator crash")):
            broken = service.run_engines(
                symbol="PARTIAL",
                exchange="NSE",
                price_df=full_prices,
                financials=_strong_fundamentals(),
                news_headlines=["PARTIAL wins new orders and revenue growth"],
            )
        assert broken.components["technical"].score is None
        assert broken.components["technical"].insufficient_evidence is True
        assert broken.data_quality["component_status"]["technical"] == "error"
        assert any("Technical engine error" in w for w in broken.warnings)
        # Remaining valid engines (fundamental + sentiment -> weight 0.40 < 0.50) stay honest
        assert broken.decision == "INSUFFICIENT_EVIDENCE"

    def test_yahoo_normalization_and_zero_preservation(self):
        y_mapped = _yahoo_info_to_fundamental_dict(
            {"roe": 0.22, "debt_to_equity": 45.0, "pe_ratio": 15.0, "source": "yfinance"},
            provider_name="Yahoo Finance",
        )
        assert y_mapped["roe"] == pytest.approx(22.0)
        assert y_mapped["debt_to_equity"] == pytest.approx(0.45)

        y_zero = _yahoo_info_to_fundamental_dict(
            {"roe": 0.20, "debt_to_equity": 0.0, "source": "yfinance"}
        )
        assert y_zero["debt_to_equity"] == 0.0

        canon_mapped = _yahoo_info_to_fundamental_dict(
            {"roe": 20.0, "debt_to_equity": 0.0, "pe_ratio": 15.0}
        )
        assert canon_mapped["roe"] == 20.0
        assert canon_mapped["debt_to_equity"] == 0.0

    def test_calendar_staleness_and_future_bar_guard(self):
        service = AnalysisService()
        fri_prices = _make_ohlcv(220, end_date=date(2026, 11, 27), seed=15)

        # Friday bar checked on Monday (1 trading session elapsed): NOT stale
        mon_bundle = service.run_engines(
            symbol="CAL",
            exchange="NSE",
            price_df=fri_prices,
            financials=_strong_fundamentals(),
            reference_date=date(2026, 11, 30),
        )
        assert mon_bundle.data_quality["data_age_days"] == 1
        assert not any("STALE_DATA" in v for v in mon_bundle.vetoes)
        assert mon_bundle.canonical.data_timestamp == "2026-11-27T00:00:00+00:00"

        # Friday bar checked on Thursday (4 trading sessions elapsed): STALE_DATA veto
        thu_bundle = service.run_engines(
            symbol="CAL",
            exchange="NSE",
            price_df=fri_prices,
            financials=_strong_fundamentals(),
            reference_date=date(2026, 12, 3),
        )
        assert thu_bundle.data_quality["data_age_days"] == 4
        assert any("STALE_DATA" in v for v in thu_bundle.vetoes)

        # Future-dated bar must not silently clamp to 0
        future_prices = _make_ohlcv(220, end_date=date(2026, 12, 1), seed=15)
        future_bundle = service.run_engines(
            symbol="CAL",
            exchange="NSE",
            price_df=future_prices,
            financials=_strong_fundamentals(),
            news_headlines=["   ", ""],
            reference_date=date(2026, 11, 30),
        )
        assert future_bundle.data_quality["data_age_days"] < 0
        assert any("STALE_DATA" in v for v in future_bundle.vetoes)
        assert future_bundle.components["risk"].decision == "RISK_REJECTED"
        assert future_bundle.components["sentiment"].score is None
        assert future_bundle.components["sentiment"].insufficient_evidence is True
        assert any("exceeds reference date" in w for w in future_bundle.warnings)


class TestAnalysisAPIAndDatabaseIntegration:
    @pytest.mark.asyncio
    async def test_api_db_persistence_retrieval_idempotency_and_rollback(self, monkeypatch):
        assert settings.trading_mode.value == "PAPER"
        assert settings.initial_capital == 5000.0
        assert settings.analysis_allow_provider_fallback is False

        async_url = _get_test_db_async_url()
        if async_url is None:
            pytest.skip("TEST_DATABASE_URL not configured")

        engine = create_async_engine(async_url, future=True)
        try:
            async with engine.connect() as conn:
                outer_tx = await conn.begin()
                session = AsyncSession(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
                try:
                    # Seed user + 2 instruments (for cross-sectional quant) + prices + fundamentals + news + index
                    user = User(
                        email="stage04_test@stockpile.local",
                        password_hash=hash_password("TestPass123!"),
                        is_active=True,
                    )
                    session.add(user)
                    await session.flush()

                    inst1 = Instrument(
                        isin="INE002A01018",
                        company_name="Reliance Industries Ltd",
                        sector="Energy",
                        market_cap_category=MarketCapCategory.LARGE,
                        active=True,
                    )
                    inst2 = Instrument(
                        isin="INE009A01021",
                        company_name="Infosys Ltd",
                        sector="Information Technology",
                        market_cap_category=MarketCapCategory.LARGE,
                        active=True,
                    )
                    inst3 = Instrument(
                        isin="INE467B01029",
                        company_name="Tata Consultancy Services Ltd",
                        sector="Information Technology",
                        market_cap_category=MarketCapCategory.LARGE,
                        active=True,
                    )
                    session.add_all([inst1, inst2, inst3])
                    await session.flush()

                    session.add_all([
                        ExchangeListing(instrument_id=inst1.id, exchange=Exchange.NSE, symbol="RELIANCE", segment="EQ"),
                        ExchangeListing(instrument_id=inst2.id, exchange=Exchange.NSE, symbol="INFY", segment="EQ"),
                        ExchangeListing(instrument_id=inst3.id, exchange=Exchange.NSE, symbol="TCS", segment="EQ"),
                    ])

                    prices1 = _make_ohlcv(220, end_date=date.today(), seed=10)
                    prices2 = _make_ohlcv(220, end_date=date.today(), seed=20)
                    for row in prices1.itertuples(index=False):
                        session.add(MarketPrice(
                            instrument_id=inst1.id,
                            trading_date=row.date,
                            open=float(row.open),
                            high=float(row.high),
                            low=float(row.low),
                            close=float(row.close),
                            volume=int(row.volume),
                            source="synthetic_stage04",
                            retrieved_at=datetime.now(UTC),
                        ))
                    for idx, row in enumerate(prices2.itertuples(index=False)):
                        session.add(MarketPrice(
                            instrument_id=inst2.id,
                            trading_date=row.date,
                            open=float(row.open),
                            high=float(row.high),
                            low=float(row.low),
                            close=float(row.close),
                            volume=int(row.volume),
                            source="synthetic_stage04",
                            retrieved_at=datetime.now(UTC),
                        ))
                        if idx >= 190:
                            session.add(DailyReturn(
                                instrument_id=inst2.id,
                                date=row.date,
                                return_1d=0.005,
                                return_20d=0.08,
                            ))
                    for idx, row in enumerate(prices1.itertuples(index=False)):
                        if idx >= 190:
                            session.add(DailyReturn(
                                instrument_id=inst1.id,
                                date=row.date,
                                return_1d=0.002,
                                return_20d=0.04,
                            ))

                    for f in _strong_fundamentals():
                        session.add(Fundamental(instrument_id=inst1.id, **f))
                    session.add(Fundamental(
                        instrument_id=inst2.id,
                        fiscal_year=2026,
                        period_end_date=date(2026, 3, 31),
                        revenue=40000,
                        net_profit=9000,
                        roe=25.0,
                        roce=30.0,
                        pe_ratio=22.0,
                        pb_ratio=4.0,
                        operating_margin=22.0,
                        free_cash_flow=7000,
                    ))

                    idx_df = _make_ohlcv(220, end_date=date.today(), seed=30)
                    for row in idx_df.itertuples(index=False):
                        session.add(MarketIndex(
                            name="NIFTY 50",
                            date=row.date,
                            open=float(row.open),
                            high=float(row.high),
                            low=float(row.low),
                            close=float(row.close),
                            volume=None,
                            source="synthetic_stage04",
                            retrieved_at=datetime.now(UTC),
                        ))

                    session.add(NewsEvent(
                        instrument_id=inst1.id,
                        headline="RELIANCE reports strong results and margin expansion",
                        source="synthetic",
                        published_at=datetime.now(UTC),
                    ))
                    # Whitespace-only news for INFY must be ignored (sentiment=None, not 50.0)
                    session.add(NewsEvent(
                        instrument_id=inst2.id,
                        headline="   ",
                        source="synthetic",
                        published_at=datetime.now(UTC),
                    ))
                    # Legacy row without 'canonical' JSONB key but INSUFFICIENT_EVIDENCE
                    session.add(StockAnalysis(
                        instrument_id=inst2.id,
                        analysis_date=date(2026, 11, 20),
                        composite_score=0.0,
                        decision=Decision.INSUFFICIENT_EVIDENCE,
                        data_quality={"insufficient_evidence": True, "data_coverage": 0.25},
                        evidence={"items": []},
                    ))
                    await session.flush()

                    async def _override_get_db():
                        yield session

                    app.dependency_overrides[get_db] = _override_get_db
                    token = create_access_token(user.id)
                    headers = {"Authorization": f"Bearer {token}"}

                    try:
                        transport = httpx.ASGITransport(app=app)
                        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                            # Unauthenticated requests rejected across all 4 endpoints
                            for route in (
                                "/api/v1/analysis/RELIANCE",
                                "/api/v1/analysis/RELIANCE/latest",
                                "/api/v1/analysis/RELIANCE/technical",
                                "/api/v1/analysis/RELIANCE/fundamental",
                            ):
                                unauth = await client.get(route)
                                assert unauth.status_code in (401, 403)

                            # Invalid path symbols return 422 instead of hitting Pydantic 500
                            bad_ws = await client.get("/api/v1/analysis/%20%20", headers=headers)
                            assert bad_ws.status_code == 422
                            bad_len = await client.get(f"/api/v1/analysis/{'X' * 33}", headers=headers)
                            assert bad_len.status_code == 422

                            # Missing persisted row on specific date returns 404
                            missing_latest = await client.get(
                                "/api/v1/analysis/RELIANCE/latest?exchange=NSE&analysis_date=2020-01-01",
                                headers=headers,
                            )
                            assert missing_latest.status_code == 404

                            # Legacy INSUFFICIENT_EVIDENCE row deserializes safely with score=None
                            legacy_latest = await client.get(
                                "/api/v1/analysis/INFY/latest?exchange=NSE&analysis_date=2026-11-20",
                                headers=headers,
                            )
                            assert legacy_latest.status_code == 200
                            assert legacy_latest.json()["canonical"]["score"] is None
                            assert legacy_latest.json()["canonical"]["insufficient_evidence"] is True

                            # Full DB-backed analysis + persistence (zero provider calls)
                            with patch("backend.app.services.analysis_service.get_registry", side_effect=AssertionError("DB data present")):
                                resp1 = await client.get("/api/v1/analysis/RELIANCE?exchange=NSE", headers=headers)
                            assert resp1.status_code == 200
                            body1 = resp1.json()
                            assert body1["persisted"] is True
                            assert body1["symbol"] == "RELIANCE"
                            assert body1["instrument_id"] == inst1.id
                            assert body1["canonical"]["component"] == "composite"
                            assert body1["canonical"]["data_timestamp"].endswith("+00:00")
                            assert body1["scores"]["technical_score"] is not None
                            assert body1["scores"]["fundamental_score"] is not None
                            assert body1["scores"]["sentiment_score"] is not None
                            assert body1["scores"]["quality_score"] is not None
                            assert isinstance(body1["evidence"], list) and len(body1["evidence"]) > 0
                            assert "risk" in body1["components"]

                            # Idempotent rerun on same date must update cleanly without duplicates
                            resp2 = await client.get("/api/v1/analysis/RELIANCE?exchange=NSE", headers=headers)
                            assert resp2.status_code == 200
                            row_count = (
                                await session.execute(
                                    select(func.count(StockAnalysis.id)).where(
                                        StockAnalysis.instrument_id == inst1.id
                                    )
                                )
                            ).scalar_one()
                            assert row_count == 1

                            # Retrieval endpoint preserves persisted scores, canonical & metadata
                            latest = await client.get("/api/v1/analysis/RELIANCE/latest?exchange=NSE", headers=headers)
                            assert latest.status_code == 200
                            latest_body = latest.json()
                            assert latest_body["persisted"] is True
                            assert latest_body["scores"] == body1["scores"]
                            assert latest_body["decision"] == body1["decision"]
                            assert latest_body["canonical"] == body1["canonical"]
                            assert latest_body["data_quality"] == body1["data_quality"]

                            # Technical and Fundamental sub-endpoints (regression check for broken analysis.py)
                            tech_resp = await client.get("/api/v1/analysis/RELIANCE/technical?exchange=NSE", headers=headers)
                            assert tech_resp.status_code == 200
                            tech_json = tech_resp.json()
                            assert tech_json["component"] == "technical"
                            assert tech_json["trend"] in ("BULLISH", "BEARISH", "SIDEWAYS")
                            assert tech_json["canonical"]["data_timestamp"].endswith("+00:00")

                            fund_resp = await client.get("/api/v1/analysis/RELIANCE/fundamental?exchange=NSE", headers=headers)
                            assert fund_resp.status_code == 200
                            fund_json = fund_resp.json()
                            assert fund_json["component"] == "fundamental"
                            assert fund_json["piotroski_score"] == fund_json["piotroski_f_score"]
                            assert "growth" in fund_json["breakdown"]
                            assert fund_json["canonical"]["data_timestamp"].endswith("+00:00")

                            # Whitespace-only DB news on INFY stays unavailable (sentiment=None)
                            infy_resp = await client.get("/api/v1/analysis/INFY?exchange=NSE", headers=headers)
                            assert infy_resp.status_code == 200
                            assert infy_resp.json()["scores"]["sentiment_score"] is None
                            assert infy_resp.json()["components"]["sentiment"]["insufficient_evidence"] is True

                            # Default DB-only boundary: analysis & market routes block implicit fallback
                            with (
                                patch("backend.app.services.analysis_service.get_registry", side_effect=AssertionError("Fallback must be blocked by default")),
                                patch("backend.app.api.market.get_registry", side_effect=AssertionError("Market fallback must be blocked by default")),
                            ):
                                no_db_full = await client.get("/api/v1/analysis/UNREGISTERED?exchange=NSE", headers=headers)
                                no_db_tech = await client.get("/api/v1/analysis/UNREGISTERED/technical?exchange=NSE", headers=headers)
                                no_db_fund_unreg = await client.get("/api/v1/analysis/UNREGISTERED/fundamental?exchange=NSE", headers=headers)
                                no_db_hist = await client.get("/api/v1/market/instruments/UNREGISTERED/history?exchange=NSE", headers=headers)
                                assert no_db_full.status_code == 404
                                assert no_db_tech.status_code == 404
                                assert no_db_fund_unreg.status_code == 404
                                assert no_db_hist.status_code == 404

                                # Registered DB instrument with empty fundamentals returns honest insufficient_evidence
                                tcs_fund = await client.get("/api/v1/analysis/TCS/fundamental?exchange=NSE", headers=headers)
                                assert tcs_fund.status_code == 200
                                tcs_json = tcs_fund.json()
                                assert tcs_json["score"] is None
                                assert tcs_json["insufficient_evidence"] is True
                                assert tcs_json["source"] == "postgresql"

                                # DB-backed market endpoints never hit provider when fallback is disabled
                                rel_hist = await client.get("/api/v1/market/instruments/RELIANCE/history?exchange=NSE", headers=headers)
                                assert rel_hist.status_code == 200
                                assert rel_hist.json()["source"] == "postgresql"
                                assert rel_hist.json()["count"] == 220

                                mkt_ov = await client.get("/api/v1/market/overview", headers=headers)
                                assert mkt_ov.status_code == 200
                                ov_json = mkt_ov.json()
                                assert ov_json["nifty_50"] is not None
                                assert ov_json["sensex"] is None
                                assert ov_json["source"] == "postgresql"

                            # Explicit opt-in fallback in DEVELOPMENT: permitted with provenance + warning
                            fake_prov = _FakeProvider(
                                price_df=_make_ohlcv(220, end_date=date.today(), seed=7),
                                stock_info={"roe": 18.0, "pe_ratio": 15.0, "debt_to_equity": 0.0, "eps": 25.0, "revenue": 10000, "free_cash_flow": 1000},
                            )
                            monkeypatch.setattr(settings, "analysis_allow_provider_fallback", True)
                            with (
                                patch("backend.app.services.analysis_service.get_registry") as mock_reg,
                                patch("backend.app.api.market.get_registry") as mock_mkt_reg,
                            ):
                                mock_reg.return_value.get_primary.return_value = fake_prov
                                mock_mkt_reg.return_value.get_primary.return_value = fake_prov
                                unreg = await client.get("/api/v1/analysis/UNREGISTERED?exchange=NSE", headers=headers)
                                opt_hist = await client.get("/api/v1/market/instruments/UNREGISTERED/history?exchange=NSE", headers=headers)
                                opt_ov = await client.get("/api/v1/market/overview", headers=headers)
                            assert unreg.status_code == 200
                            unreg_body = unreg.json()
                            assert unreg_body["persisted"] is False
                            assert unreg_body["instrument_id"] is None
                            assert unreg_body["source"] == "synthetic_fixture"
                            assert unreg_body["data_quality"]["provider_is_official_feed"] is False
                            assert unreg_body["data_quality"]["retrieved_at"] is not None
                            assert any("not registered" in w for w in unreg_body["warnings"])
                            assert any("unofficial fallback provider" in w for w in unreg_body["warnings"])
                            assert opt_hist.status_code == 200
                            assert opt_hist.json()["source"] == "synthetic_fixture"
                            assert opt_hist.json()["is_official_feed"] is False
                            assert opt_ov.status_code == 200
                            assert opt_ov.json()["sensex"] is not None
                            assert "synthetic_fixture" in opt_ov.json()["source"]

                            # Provider outage -> 502 without leaking raw provider exception text; empty -> 404
                            with patch("backend.app.services.analysis_service.get_registry") as mock_reg:
                                mock_reg.return_value.get_primary.return_value = _FakeProvider(fail_prices=True)
                                err502 = await client.get("/api/v1/analysis/OUTAGE?exchange=NSE", headers=headers)
                                err502_t = await client.get("/api/v1/analysis/OUTAGE/technical?exchange=NSE", headers=headers)
                                err502_f = await client.get("/api/v1/analysis/OUTAGE/fundamental?exchange=NSE", headers=headers)
                            assert err502.status_code == 502 and "Simulated" not in err502.json()["detail"]
                            assert err502_t.status_code == 502 and "Simulated" not in err502_t.json()["detail"]
                            assert err502_f.status_code == 502

                            with patch("backend.app.services.analysis_service.get_registry") as mock_reg:
                                mock_reg.return_value.get_primary.return_value = _FakeProvider(price_df=pd.DataFrame())
                                err404 = await client.get("/api/v1/analysis/MISSING?exchange=NSE", headers=headers)
                                err404_t = await client.get("/api/v1/analysis/MISSING/technical?exchange=NSE", headers=headers)
                            assert err404.status_code == 404
                            assert err404_t.status_code == 404

                            # yfinance_enabled=False blocks fallback even if analysis_allow_provider_fallback=True or injected
                            svc = AnalysisService()
                            monkeypatch.setattr(settings, "yfinance_enabled", False)
                            with pytest.raises(DataNotFoundError):
                                await svc.analyze_and_persist(
                                    session, "UNREGISTERED", provider=fake_prov, allow_provider_fallback=True
                                )
                            blocked_hist = await client.get("/api/v1/market/instruments/UNREGISTERED/history?exchange=NSE", headers=headers)
                            assert blocked_hist.status_code == 404

                            # Production unconditionally blocks fallback even with allow_provider_fallback=True and provider injected
                            monkeypatch.setattr(settings, "yfinance_enabled", True)
                            monkeypatch.setattr(settings, "app_env", Environment.PRODUCTION)
                            with pytest.raises(DataNotFoundError):
                                await svc.analyze_and_persist(
                                    session, "UNREGISTERED", provider=fake_prov, allow_provider_fallback=True
                                )
                            with pytest.raises(DataNotFoundError):
                                await svc.get_technical_only(
                                    session, "UNREGISTERED", provider=fake_prov, allow_provider_fallback=True
                                )
                            with pytest.raises(DataNotFoundError):
                                await svc.get_fundamental_only(
                                    session, "UNREGISTERED", provider=fake_prov, allow_provider_fallback=True
                                )
                            prod_tcs = await svc.get_fundamental_only(
                                session, "TCS", provider=fake_prov, allow_provider_fallback=True
                            )
                            assert prod_tcs["insufficient_evidence"] is True and prod_tcs["score"] is None
                            prod_hist = await client.get("/api/v1/market/instruments/UNREGISTERED/history?exchange=NSE", headers=headers)
                            assert prod_hist.status_code == 404
                            prod_ov = await client.get("/api/v1/market/overview", headers=headers)
                            assert prod_ov.status_code == 200 and prod_ov.json()["sensex"] is None

                            # Simulated DB flush error must fail closed (HTTP 500, no raw SQL detail leaked)
                            monkeypatch.setattr(settings, "app_env", Environment.DEVELOPMENT)
                            monkeypatch.setattr(settings, "analysis_allow_provider_fallback", False)
                            with patch.object(session, "flush", side_effect=SQLAlchemyError("SELECT secret FROM users WHERE id=1")):
                                err500 = await client.get("/api/v1/analysis/RELIANCE?exchange=NSE", headers=headers)
                            assert err500.status_code == 500
                            assert "SELECT" not in err500.json()["detail"]
                    finally:
                        app.dependency_overrides.clear()
                finally:
                    await session.close()
                    if outer_tx.is_active:
                        await outer_tx.rollback()
        finally:
            await engine.dispose()
