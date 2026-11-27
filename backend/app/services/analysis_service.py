"""
StockPile — Stock Analysis Orchestration & Persistence Service (Stage 0.4)

Loads market, fundamental, index, and news data DB-first (with explicit
provider fallback when DB prices are absent), runs Stage 0.3 engines through
canonical ADR-008 adapters without fabricating missing metrics, and performs
idempotent transactional persistence to PostgreSQL `stock_analyses`.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pandas as pd
import structlog
from sqlalchemy import desc, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.config import Environment, settings
from backend.app.core.market_calendar import IST, IndianMarketCalendar
from backend.app.data.ingestion.fundamental_loader import select_point_in_time_fundamentals
from backend.app.data.providers.base import MarketDataProvider
from backend.app.data.providers.registry import get_registry
from backend.app.database.models.analysis import Decision, NewsEvent, StockAnalysis
from backend.app.database.models.fundamental import Fundamental
from backend.app.database.models.instrument import Exchange, ExchangeListing, Instrument
from backend.app.database.models.market_data import DailyReturn, MarketIndex, MarketPrice
from backend.app.engines.contracts import (
    AnalysisResult,
    _sanitize_json_value,
    _to_finite_float,
    adapt_composite_result,
    adapt_fundamental_result,
    adapt_quant_result,
    adapt_risk_result,
    adapt_sentiment_result,
    adapt_technical_result,
    unavailable_analysis_result,
)
from backend.app.engines.fundamental.engine import FundamentalAnalyzer
from backend.app.engines.quant.factors import MarketRegime, MultiFactorModel
from backend.app.engines.risk.engine import RiskEngine
from backend.app.engines.scoring.engine import CompositeScorer
from backend.app.engines.sentiment.engine import SentimentAnalyzer
from backend.app.engines.technical.engine import TechnicalAnalyzer

logger = structlog.get_logger(__name__)
_CALENDAR = IndianMarketCalendar()


class ProviderFetchError(RuntimeError):
    """Raised when an external market data provider call fails."""


class DataNotFoundError(LookupError):
    """Raised when no usable market data exists in DB or provider."""


class PersistenceError(RuntimeError):
    """Raised when persisting or reading `stock_analyses` fails."""


@dataclass
class AnalysisBundle:
    """Complete canonical and compatibility payload returned by the analysis service."""

    instrument_id: int | None
    symbol: str
    exchange: str
    analysis_date: date
    current_price: float | None
    scores: dict[str, float | None]
    decision: str
    trend: str | None
    momentum: str | None
    volatility_regime: str | None
    technical_indicators: dict[str, Any]
    fundamental_metrics: dict[str, Any]
    evidence: list[dict[str, Any]]
    vetoes: list[str]
    warnings: list[str]
    missing_fields: list[str]
    data_coverage: float
    insufficient_evidence: bool
    data_quality: dict[str, Any]
    risk_warnings: list[str]
    persisted: bool
    source: str
    methodology_version: str
    canonical: AnalysisResult
    components: dict[str, AnalysisResult]


def _normalize_date(val: Any) -> date | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, pd.Timestamp):
        if pd.isna(val):
            return None
        ts_date = val.date()
        return ts_date if isinstance(ts_date, date) else None
    if isinstance(val, str):
        try:
            return date.fromisoformat(val[:10])
        except ValueError:
            return None
    return None


def _date_to_utc_iso(val: Any, fallback: str | None = None) -> str | None:
    """Normalize a date/datetime/ISO string to a timezone-aware UTC ISO-8601 timestamp."""
    if val is None or (isinstance(val, str) and not val.strip()):
        return fallback
    if isinstance(val, datetime):
        dt = val if val.tzinfo is not None else val.replace(tzinfo=UTC)
        return dt.astimezone(UTC).isoformat()
    if isinstance(val, date):
        return datetime(val.year, val.month, val.day, tzinfo=UTC).isoformat()
    if isinstance(val, str):
        s = val.strip()
        try:
            if len(s) == 10 and s[4] == "-" and s[7] == "-":
                d = date.fromisoformat(s)
                return datetime(d.year, d.month, d.day, tzinfo=UTC).isoformat()
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            dt = dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
            return dt.astimezone(UTC).isoformat()
        except ValueError:
            return fallback
    return fallback


def _volatility_regime_label(tech_indicators: dict[str, Any]) -> str | None:
    bw = _to_finite_float(tech_indicators.get("bb_bandwidth"))
    if bw is None:
        return None
    if bw < 0.03:
        return "LOW"
    if bw <= 0.08:
        return "NORMAL"
    if bw <= 0.15:
        return "HIGH"
    return "EXTREME"


def _fundamental_row_to_dict(row: Fundamental) -> dict[str, Any]:
    return {
        "fiscal_year": row.fiscal_year,
        "fiscal_quarter": row.fiscal_quarter,
        "filing_revision": row.filing_revision,
        "is_consolidated": row.is_consolidated,
        "is_restated": row.is_restated,
        "is_synthetic": row.is_synthetic,
        "period_end_date": row.period_end_date,
        "published_at": row.published_at,
        "revenue": _to_finite_float(row.revenue),
        "gross_profit": _to_finite_float(row.gross_profit),
        "operating_profit": _to_finite_float(row.operating_profit),
        "net_profit": _to_finite_float(row.net_profit),
        "eps": _to_finite_float(row.eps),
        "total_assets": _to_finite_float(row.total_assets),
        "current_assets": _to_finite_float(row.current_assets),
        "current_liabilities": _to_finite_float(row.current_liabilities),
        "long_term_debt": _to_finite_float(row.long_term_debt),
        "total_liabilities": _to_finite_float(row.total_liabilities),
        "retained_earnings": _to_finite_float(row.retained_earnings),
        "operating_cash_flow": _to_finite_float(row.operating_cash_flow),
        "shares_outstanding": _to_finite_float(row.shares_outstanding),
        "book_value": _to_finite_float(row.book_value),
        "roe": _to_finite_float(row.roe),
        "roce": _to_finite_float(row.roce),
        "debt_to_equity": _to_finite_float(row.debt_to_equity),
        "operating_margin": _to_finite_float(row.operating_margin),
        "free_cash_flow": _to_finite_float(row.free_cash_flow),
        "promoter_holding_pct": _to_finite_float(row.promoter_holding_pct),
        "promoter_pledge_pct": _to_finite_float(row.promoter_pledge_pct),
        "dividend_yield": _to_finite_float(row.dividend_yield),
        "pe_ratio": _to_finite_float(row.pe_ratio),
        "pb_ratio": _to_finite_float(row.pb_ratio),
        "ev_ebitda": _to_finite_float(row.ev_ebitda),
        "current_ratio": _to_finite_float(row.current_ratio),
        "interest_coverage": _to_finite_float(row.interest_coverage),
    }


def _yahoo_info_to_fundamental_dict(
    info: dict[str, Any],
    *,
    provider_name: str | None = None,
) -> dict[str, Any]:
    """Normalize provider `get_stock_info` dict without fabricating missing metrics.

    Yahoo Finance (`yfinance`) reports `returnOnEquity` as a decimal ratio (e.g.
    `0.22` -> `22.0%`) and `debtToEquity` in percentage points (e.g. `45.0` ->
    `0.45x`). Canonical providers emit percentage ROE and ratio D/E directly.
    Zero values such as `debt_to_equity == 0.0` are always preserved.
    """
    prov_norm = (provider_name or "").strip().lower()
    src_norm = str(info.get("source") or "").strip().lower()
    is_yahoo = (
        "yahoo" in prov_norm
        or "yfinance" in prov_norm
        or src_norm in {"yfinance", "yahoo", "yahoo finance"}
    )
    raw_roe = _to_finite_float(info.get("roe"))
    raw_de = _to_finite_float(info.get("debt_to_equity"))
    roe_pct = (raw_roe * 100.0) if (is_yahoo and raw_roe is not None) else raw_roe
    de_ratio = (raw_de / 100.0) if (is_yahoo and raw_de is not None) else raw_de
    return {
        "roe": roe_pct,
        "pe_ratio": _to_finite_float(info.get("pe_ratio")),
        "pb_ratio": _to_finite_float(info.get("pb_ratio")),
        "dividend_yield": _to_finite_float(info.get("dividend_yield")),
        "debt_to_equity": de_ratio,
        "eps": _to_finite_float(info.get("eps")),
        "revenue": _to_finite_float(info.get("revenue")),
        "net_profit": _to_finite_float(info.get("net_income")),
        "free_cash_flow": _to_finite_float(info.get("free_cash_flow")),
        "book_value": _to_finite_float(info.get("book_value")),
    }


class AnalysisService:
    """Coordinates DB/provider loading, Stage 0.3 engine execution, and persistence."""

    def __init__(
        self,
        *,
        tech_analyzer: TechnicalAnalyzer | None = None,
        fund_analyzer: FundamentalAnalyzer | None = None,
        sentiment_analyzer: SentimentAnalyzer | None = None,
        quant_model: MultiFactorModel | None = None,
        regime_detector: MarketRegime | None = None,
        risk_engine: RiskEngine | None = None,
        composite_scorer: CompositeScorer | None = None,
    ):
        self.tech_analyzer = tech_analyzer or TechnicalAnalyzer()
        self.fund_analyzer = fund_analyzer or FundamentalAnalyzer()
        self.sentiment_analyzer = sentiment_analyzer or SentimentAnalyzer()
        self.quant_model = quant_model or MultiFactorModel()
        self.regime_detector = regime_detector or MarketRegime()
        self.risk_engine = risk_engine or RiskEngine()
        self.composite_scorer = composite_scorer or CompositeScorer()

    async def _resolve_instrument(
        self, db: AsyncSession, symbol: str, exchange: str
    ) -> Instrument | None:
        exch_enum = Exchange(exchange.upper())
        stmt = (
            select(Instrument)
            .join(ExchangeListing, ExchangeListing.instrument_id == Instrument.id)
            .where(
                ExchangeListing.symbol == symbol.upper(),
                ExchangeListing.exchange == exch_enum,
            )
        )
        res = await db.execute(stmt)
        return res.scalar_one_or_none()

    async def _load_db_prices(
        self,
        db: AsyncSession,
        instrument_id: int,
        reference_date: date | None = None,
    ) -> pd.DataFrame:
        stmt = select(MarketPrice).where(MarketPrice.instrument_id == instrument_id)
        if reference_date is not None:
            stmt = stmt.where(MarketPrice.trading_date <= reference_date)
        stmt = stmt.order_by(MarketPrice.trading_date.asc())
        rows = (await db.execute(stmt)).scalars().all()
        if not rows:
            return pd.DataFrame()
        return pd.DataFrame([
            {
                "date": r.trading_date,
                "open": float(r.open),
                "high": float(r.high),
                "low": float(r.low),
                "close": float(r.close),
                "volume": int(r.volume),
                "adjusted_close": _to_finite_float(r.adjusted_close),
                "source": r.source or "postgres",
                "retrieved_at": r.retrieved_at,
            }
            for r in rows
        ])

    async def _load_db_fundamentals_with_warnings(
        self,
        db: AsyncSession,
        instrument_id: int,
        reference_date: date | None = None,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        stmt = select(Fundamental).where(Fundamental.instrument_id == instrument_id)
        rows = (await db.execute(stmt)).scalars().all()
        if not rows:
            return [], []
        if reference_date is not None:
            selected, pit_warnings = select_point_in_time_fundamentals(
                rows,
                reference_date,
                consolidation_mode="prefer_consolidated",
                include_synthetic=True,
                allow_legacy_without_published_at=True,
                calendar=_CALENDAR,
            )
        else:
            ordered = sorted(
                rows,
                key=lambda r: (
                    r.period_end_date,
                    r.fiscal_year,
                    1 if r.is_consolidated else 0,
                    r.filing_revision,
                    r.published_at or datetime.min.replace(tzinfo=UTC),
                ),
                reverse=True,
            )
            dedup: dict[tuple[int, int | None], Fundamental] = {}
            for r in ordered:
                k = (r.fiscal_year, r.fiscal_quarter)
                if k not in dedup:
                    dedup[k] = r
            selected = sorted(
                dedup.values(),
                key=lambda r: (r.period_end_date, r.fiscal_year, r.fiscal_quarter or 0),
                reverse=True,
            )
            pit_warnings = []
            legacy_cnt = sum(1 for r in selected if r.published_at is None)
            if legacy_cnt:
                pit_warnings.append(
                    f"NON_PIT_LEGACY_ROW: included {legacy_cnt} legacy row(s) without published_at"
                )
            if any(r.is_synthetic for r in selected):
                pit_warnings.append(
                    "SYNTHETIC_FUNDAMENTAL_DATA: Analysis includes synthetic fundamental fixtures (is_synthetic=True)"
                )
        return [_fundamental_row_to_dict(r) for r in selected], pit_warnings

    async def _load_db_fundamentals(
        self,
        db: AsyncSession,
        instrument_id: int,
        reference_date: date | None = None,
    ) -> list[dict[str, Any]]:
        records, _ = await self._load_db_fundamentals_with_warnings(
            db, instrument_id, reference_date=reference_date
        )
        return records

    async def _load_db_index(
        self,
        db: AsyncSession,
        reference_date: date | None = None,
    ) -> pd.DataFrame:
        stmt = select(MarketIndex).where(MarketIndex.name.in_(["NIFTY 50", "NIFTY_50", "^NSEI"]))
        if reference_date is not None:
            stmt = stmt.where(MarketIndex.date <= reference_date)
        stmt = stmt.order_by(MarketIndex.date.asc())
        rows = (await db.execute(stmt)).scalars().all()
        if not rows:
            return pd.DataFrame()
        return pd.DataFrame([
            {
                "date": r.date,
                "open": float(r.open),
                "high": float(r.high),
                "low": float(r.low),
                "close": float(r.close),
            }
            for r in rows
        ])

    async def _load_db_news(
        self,
        db: AsyncSession,
        instrument_id: int,
        reference_date: date | None = None,
    ) -> list[str]:
        stmt = select(NewsEvent).where(NewsEvent.instrument_id == instrument_id)
        if reference_date is not None:
            ref_end_utc = datetime(
                reference_date.year,
                reference_date.month,
                reference_date.day,
                23,
                59,
                59,
                999999,
                tzinfo=UTC,
            )
            stmt = stmt.where(NewsEvent.published_at <= ref_end_utc)
        stmt = stmt.order_by(desc(NewsEvent.published_at)).limit(25)
        rows = (await db.execute(stmt)).scalars().all()
        return [r.headline.strip() for r in rows if r.headline and r.headline.strip()]

    async def _load_db_quant_universe_with_warnings(
        self,
        db: AsyncSession,
        target_instrument_id: int,
        reference_date: date | None = None,
        *,
        include_synthetic: bool = True,
        allow_legacy_without_published_at: bool = True,
    ) -> tuple[pd.DataFrame, list[str]]:
        """Build latest DB cross-sectional factor DataFrame and aggregate PIT warnings."""
        fund_stmt = select(Fundamental)
        ret_stmt = select(DailyReturn)
        if reference_date is not None:
            fund_stmt = fund_stmt.where(Fundamental.period_end_date <= reference_date)
            ret_stmt = ret_stmt.where(DailyReturn.date <= reference_date)

        fund_rows = (
            await db.execute(
                fund_stmt.order_by(
                    Fundamental.instrument_id.asc(),
                    Fundamental.period_end_date.desc(),
                    Fundamental.is_consolidated.desc(),
                    Fundamental.filing_revision.desc(),
                )
            )
        ).scalars().all()
        latest_fund: dict[int, Fundamental] = {}
        grouped_fund: dict[int, list[Fundamental]] = {}
        for row in fund_rows:
            grouped_fund.setdefault(row.instrument_id, []).append(row)

        legacy_peers = 0
        synthetic_peers = 0
        excluded_legacy_peers = 0
        other_warnings: list[str] = []

        for iid, f_list in grouped_fund.items():
            if reference_date is not None:
                pit_sel, pit_warnings = select_point_in_time_fundamentals(
                    f_list,
                    reference_date,
                    consolidation_mode="prefer_consolidated",
                    include_synthetic=include_synthetic,
                    allow_legacy_without_published_at=allow_legacy_without_published_at,
                    calendar=_CALENDAR,
                )
                for w in pit_warnings:
                    if "NON_PIT_LEGACY_ROW" in w:
                        legacy_peers += 1
                    elif "SYNTHETIC_FUNDAMENTAL_DATA" in w:
                        synthetic_peers += 1
                    elif "legacy fundamental row(s) with NULL published_at" in w:
                        excluded_legacy_peers += 1
                    elif w not in other_warnings:
                        other_warnings.append(w)
                if pit_sel:
                    latest_fund[iid] = pit_sel[0]
            else:
                eligible_rows = [
                    r for r in f_list if include_synthetic or not bool(r.is_synthetic)
                ]
                if not allow_legacy_without_published_at:
                    skipped_cnt = sum(1 for r in eligible_rows if r.published_at is None)
                    if skipped_cnt:
                        excluded_legacy_peers += 1
                    eligible_rows = [r for r in eligible_rows if r.published_at is not None]
                if eligible_rows:
                    chosen = eligible_rows[0]
                    latest_fund[iid] = chosen
                    if chosen.published_at is None:
                        legacy_peers += 1
                    if chosen.is_synthetic:
                        synthetic_peers += 1

        ret_rows = (
            await db.execute(
                ret_stmt.order_by(DailyReturn.instrument_id.asc(), DailyReturn.date.desc())
            )
        ).scalars().all()
        latest_ret: dict[int, DailyReturn] = {}
        vol_60: dict[int, float] = {}
        ret_buckets: dict[int, list[float]] = {}
        for r in ret_rows:
            if r.instrument_id not in latest_ret:
                latest_ret[r.instrument_id] = r
            bucket = ret_buckets.setdefault(r.instrument_id, [])
            if len(bucket) < 60 and r.return_1d is not None:
                bucket.append(float(r.return_1d))
        for iid, vals in ret_buckets.items():
            if len(vals) >= 20:
                std_val = float(pd.Series(vals).std(ddof=1))
                if std_val > 0:
                    vol_60[iid] = std_val * (252.0**0.5)

        all_ids = set(latest_fund.keys()) | set(latest_ret.keys())
        if target_instrument_id not in all_ids or len(all_ids) < 2:
            quant_warnings: list[str] = []
            if excluded_legacy_peers > 0:
                quant_warnings.append(
                    f"Excluded legacy fundamental row(s) with NULL published_at across {excluded_legacy_peers} quant-universe instrument(s)"
                )
            return pd.DataFrame(), quant_warnings

        quant_warnings = list(other_warnings)
        if excluded_legacy_peers > 0:
            quant_warnings.append(
                f"Excluded legacy fundamental row(s) with NULL published_at across {excluded_legacy_peers} quant-universe instrument(s)"
            )
        if legacy_peers > 0:
            quant_warnings.append(
                f"NON_PIT_LEGACY_ROW: quant universe included legacy fundamental row(s) without published_at across {legacy_peers} instrument(s) using period_end_date fallback"
            )
        if synthetic_peers > 0:
            quant_warnings.append(
                f"SYNTHETIC_FUNDAMENTAL_DATA: Quant universe includes synthetic fundamental fixtures (is_synthetic=True) across {synthetic_peers} instrument(s)"
            )

        records: list[dict[str, Any]] = []
        for iid in sorted(all_ids):
            f = latest_fund.get(iid)
            dr = latest_ret.get(iid)
            records.append({
                "instrument_id": iid,
                "pb_ratio": _to_finite_float(f.pb_ratio) if f else None,
                "pe_ratio": _to_finite_float(f.pe_ratio) if f else None,
                "free_cash_flow": _to_finite_float(f.free_cash_flow) if f else None,
                "roe": _to_finite_float(f.roe) if f else None,
                "roce": _to_finite_float(f.roce) if f else None,
                "operating_margin": _to_finite_float(f.operating_margin) if f else None,
                "return_20d": _to_finite_float(dr.return_20d) if dr else None,
                "volatility_60d": vol_60.get(iid),
            })
        return pd.DataFrame(records).set_index("instrument_id"), quant_warnings

    async def _load_db_quant_universe(
        self,
        db: AsyncSession,
        target_instrument_id: int,
        reference_date: date | None = None,
    ) -> pd.DataFrame:
        """Build latest DB cross-sectional factor DataFrame indexed by instrument_id."""
        df, _ = await self._load_db_quant_universe_with_warnings(
            db, target_instrument_id, reference_date=reference_date
        )
        return df

    @staticmethod
    def _filter_df_by_reference_date(
        df: pd.DataFrame | None, reference_date: date | None
    ) -> pd.DataFrame:
        if df is None or df.empty:
            return pd.DataFrame()
        if reference_date is None or "date" not in df.columns:
            return df
        dt_series = pd.to_datetime(df["date"], errors="coerce").dt.date
        return df.loc[dt_series.notna() & (dt_series <= reference_date)].copy()

    @staticmethod
    def _resolve_provider_fallback(allow_provider_fallback: bool | None) -> tuple[bool, str | None]:
        """Enforce environment and configuration boundaries on external providers."""
        if settings.app_env == Environment.PRODUCTION:
            return (
                False,
                "External market-data providers are unconditionally blocked in production",
            )
        if not settings.yfinance_enabled:
            return (
                False,
                "External market-data providers are disabled (yfinance_enabled=False)",
            )
        effective = (
            settings.analysis_allow_provider_fallback
            if allow_provider_fallback is None
            else bool(allow_provider_fallback)
        )
        if not effective:
            return (
                False,
                "External provider fallback is disabled by default (analysis_allow_provider_fallback=False)",
            )
        return True, None

    async def _load_data_context(
        self,
        db: AsyncSession,
        symbol: str,
        exchange: str,
        *,
        provider: MarketDataProvider | None = None,
        allow_provider_fallback: bool | None = None,
        include_fundamentals: bool = True,
        include_news: bool = True,
        include_quant: bool = True,
        reference_date: date | None = None,
    ) -> dict[str, Any]:
        price_df = pd.DataFrame()
        financials: list[dict[str, Any]] = []
        benchmark_df = pd.DataFrame()
        news_headlines: list[str] = []
        quant_universe = pd.DataFrame()
        source_labels: list[str] = []
        extra_warnings: list[str] = []
        retrieved_at_iso: str | None = None
        provider_is_official_feed: bool | None = None

        try:
            instrument = await self._resolve_instrument(db, symbol, exchange)
            if instrument is not None:
                price_df = await self._load_db_prices(db, instrument.id, reference_date=reference_date)
                benchmark_df = await self._load_db_index(db, reference_date=reference_date)
                if include_fundamentals:
                    financials, fund_warnings = await self._load_db_fundamentals_with_warnings(
                        db, instrument.id, reference_date=reference_date
                    )
                    extra_warnings.extend(w for w in fund_warnings if w not in extra_warnings)
                if include_news:
                    news_headlines = await self._load_db_news(
                        db, instrument.id, reference_date=reference_date
                    )
                if include_quant:
                    quant_universe, quant_warnings = await self._load_db_quant_universe_with_warnings(
                        db, instrument.id, reference_date=reference_date
                    )
                    extra_warnings.extend(w for w in quant_warnings if w not in extra_warnings)
                if not price_df.empty:
                    source_labels.append("postgresql")
                    if "retrieved_at" in price_df.columns and not price_df["retrieved_at"].dropna().empty:
                        retrieved_at_iso = _date_to_utc_iso(price_df["retrieved_at"].dropna().iloc[-1])
            else:
                extra_warnings.append(
                    f"Instrument {symbol.upper()} ({exchange.upper()}) is not registered in instruments table; "
                    "analysis cannot be persisted to stock_analyses"
                )
        except SQLAlchemyError as exc:
            logger.error("Failed to query analysis context from DB", symbol=symbol, error=str(exc))
            raise PersistenceError("Database query failed") from exc

        if price_df.empty:
            can_fallback, block_reason = self._resolve_provider_fallback(allow_provider_fallback)
            if not can_fallback:
                raise DataNotFoundError(
                    f"No historical price data in DB for {symbol.upper()} ({exchange.upper()}); {block_reason}"
                )
            prov = provider or get_registry().get_primary()
            prov_info = prov.get_provider_info()
            prov_name = prov_info.name
            provider_is_official_feed = bool(prov_info.is_official_feed)
            try:
                raw_prices = await asyncio.to_thread(
                    prov.get_historical_prices, symbol.upper(), exchange.upper()
                )
            except Exception as exc:
                logger.warning(
                    "Market data provider historical price fetch failed",
                    symbol=symbol.upper(),
                    provider=prov_name,
                    error=str(exc),
                )
                raise ProviderFetchError(
                    f"Market data provider unavailable for {symbol.upper()}"
                ) from exc

            price_df = self._filter_df_by_reference_date(raw_prices, reference_date)
            if price_df.empty:
                raise DataNotFoundError(f"No historical price data found for {symbol.upper()}")
            source_labels.append(prov_name)
            if "retrieved_at" in price_df.columns and not price_df["retrieved_at"].dropna().empty:
                retrieved_at_iso = _date_to_utc_iso(price_df["retrieved_at"].dropna().iloc[-1])
            retrieved_at_iso = retrieved_at_iso or datetime.now(UTC).isoformat()
            if not provider_is_official_feed:
                extra_warnings.append(
                    f"Data sourced from unofficial fallback provider ({prov_name}) "
                    f"retrieved at {retrieved_at_iso}; not an official exchange feed and "
                    "excluded from production readiness"
                )

            if include_fundamentals and not financials and hasattr(prov, "get_stock_info"):
                try:
                    info = await asyncio.to_thread(
                        prov.get_stock_info, symbol.upper(), exchange.upper()
                    )
                    if isinstance(info, dict) and "error" not in info:
                        mapped = _yahoo_info_to_fundamental_dict(info, provider_name=prov_name)
                        if any(v is not None for v in mapped.values()):
                            financials = [mapped]
                    elif isinstance(info, dict) and info.get("error"):
                        logger.warning(
                            "Fundamental provider returned error",
                            symbol=symbol.upper(),
                            provider=prov_name,
                            error=str(info["error"]),
                        )
                        extra_warnings.append("Fundamental provider data unavailable")
                except Exception as exc:
                    logger.warning(
                        "Fundamental provider unavailable",
                        symbol=symbol.upper(),
                        provider=prov_name,
                        error=str(exc),
                    )
                    extra_warnings.append("Fundamental provider data unavailable")

            if benchmark_df.empty:
                try:
                    raw_bench = await asyncio.to_thread(prov.get_index_data, "NIFTY_50")
                    benchmark_df = self._filter_df_by_reference_date(raw_bench, reference_date)
                except Exception as exc:
                    logger.warning(
                        "Benchmark index fetch unavailable",
                        symbol=symbol.upper(),
                        provider=prov_name,
                        error=str(exc),
                    )
                    extra_warnings.append("Benchmark index data unavailable")

        return {
            "instrument": instrument,
            "price_df": price_df,
            "financials": financials,
            "benchmark_df": benchmark_df,
            "news_headlines": news_headlines,
            "quant_universe": quant_universe,
            "source": " + ".join(source_labels) if source_labels else "unknown",
            "retrieved_at": retrieved_at_iso,
            "provider_is_official_feed": provider_is_official_feed,
            "warnings": extra_warnings,
        }

    def run_engines(
        self,
        *,
        symbol: str,
        exchange: str,
        price_df: pd.DataFrame,
        financials: list[dict[str, Any]],
        sector: str = "",
        benchmark_df: pd.DataFrame | None = None,
        news_headlines: list[str] | None = None,
        quant_universe: pd.DataFrame | None = None,
        instrument_id: int | None = None,
        is_active: bool = True,
        source: str = "unknown",
        retrieved_at: str | None = None,
        provider_is_official_feed: bool | None = None,
        reference_date: date | None = None,
        context_warnings: list[str] | None = None,
    ) -> AnalysisBundle:
        """Execute all Stage 0.3 engines cleanly through canonical ADR-008 adapters."""
        sym = symbol.upper()
        exch = exchange.upper()
        ref_date = reference_date or datetime.now(IST).date()
        warnings = list(context_warnings or [])
        component_status: dict[str, str] = {}

        # Derive latest date & current price cleanly from price_df
        work_prices = price_df.copy()
        if "date" in work_prices.columns and not work_prices.empty:
            work_prices["_dt"] = pd.to_datetime(work_prices["date"])
            work_prices = work_prices.sort_values("_dt", kind="mergesort").reset_index(drop=True)
            latest_bar_date = _normalize_date(work_prices["date"].iloc[-1]) or ref_date
        else:
            latest_bar_date = ref_date

        latest_ts = _date_to_utc_iso(latest_bar_date) or datetime.now(UTC).isoformat()
        current_price = _to_finite_float(work_prices["close"].iloc[-1]) if not work_prices.empty else None
        if latest_bar_date > ref_date:
            data_age_days = (ref_date - latest_bar_date).days
            has_stale_data = True
            warnings.append(
                f"Latest price bar date ({latest_bar_date.isoformat()}) exceeds reference date "
                f"({ref_date.isoformat()}); future-dated bar gated as untrusted"
            )
        else:
            data_age_days = _CALENDAR.trading_days_count(
                latest_bar_date + timedelta(days=1),
                ref_date,
            )
            has_stale_data = data_age_days > 2

        avg_vol_20: float | None = None
        if "volume" in work_prices.columns and len(work_prices) >= 20:
            vol_tail = pd.to_numeric(work_prices["volume"].iloc[-20:], errors="coerce").dropna()
            if len(vol_tail) >= 20:
                avg_vol_20 = float(vol_tail.mean())

        # 1. Technical Engine
        tech_raw = None
        try:
            tech_raw = self.tech_analyzer.analyze(
                work_prices,
                symbol=sym,
                benchmark_df=benchmark_df if benchmark_df is not None and not benchmark_df.empty else None,
            )
            source_prov = {
                "source": source,
                "retrieved_at": retrieved_at,
                "provider_is_official_feed": provider_is_official_feed,
            }
            tech_canon = adapt_technical_result(
                tech_raw, data_timestamp=latest_ts, provenance=source_prov
            )
            component_status["technical"] = (
                "insufficient_evidence" if tech_canon.insufficient_evidence else "ok"
            )
        except Exception as exc:
            logger.error("Technical engine failed", symbol=sym, error=str(exc))
            tech_canon = unavailable_analysis_result(
                symbol=sym,
                component="technical",
                reason=f"Technical engine error: {exc}",
                methodology_version="technical-v1.0",
                data_timestamp=latest_ts,
            )
            component_status["technical"] = "error"

        # 2. Fundamental Engine
        fund_raw = None
        try:
            fund_raw = self.fund_analyzer.analyze(
                financials,
                symbol=sym,
                sector=sector,
                current_price=current_price,
            )
            fund_ts = _date_to_utc_iso(fund_raw.data_timestamp, fallback=latest_ts)
            fund_canon = adapt_fundamental_result(
                fund_raw,
                data_timestamp=fund_ts,
                provenance={
                    "source": source,
                    "retrieved_at": retrieved_at,
                    "provider_is_official_feed": provider_is_official_feed,
                },
            )
            component_status["fundamental"] = (
                "insufficient_evidence" if fund_canon.insufficient_evidence else "ok"
            )
        except Exception as exc:
            logger.error("Fundamental engine failed", symbol=sym, error=str(exc))
            fund_canon = unavailable_analysis_result(
                symbol=sym,
                component="fundamental",
                reason=f"Fundamental engine error: {exc}",
                methodology_version="fundamental-v1.0",
                data_timestamp=latest_ts,
            )
            component_status["fundamental"] = "error"

        # 3. Sentiment Engine (zero / blank headlines -> unavailable, never fake 50.0)
        headlines = [h.strip() for h in (news_headlines or []) if isinstance(h, str) and h.strip()]
        try:
            if headlines:
                sent_raw = self.sentiment_analyzer.analyze_batch(headlines, symbol=sym)
                sent_canon = adapt_sentiment_result(
                    sent_raw, symbol=sym, items_count=len(headlines), data_timestamp=latest_ts
                )
            else:
                sent_canon = adapt_sentiment_result(
                    None, symbol=sym, items_count=0, data_timestamp=latest_ts
                )
            component_status["sentiment"] = (
                "insufficient_evidence" if sent_canon.insufficient_evidence else "ok"
            )
        except Exception as exc:
            logger.error("Sentiment engine failed", symbol=sym, error=str(exc))
            sent_canon = unavailable_analysis_result(
                symbol=sym,
                component="sentiment",
                reason=f"Sentiment engine error: {exc}",
                methodology_version="sentiment-v1.0",
                data_timestamp=latest_ts,
            )
            component_status["sentiment"] = "error"

        # 4. Quantitative Factor & Regime Engine
        regime_dict: dict[str, Any] | None = None
        try:
            if benchmark_df is not None and len(benchmark_df) >= 200:
                regime_dict = self.regime_detector.detect(benchmark_df)

            if (
                quant_universe is not None
                and not quant_universe.empty
                and len(quant_universe) >= 2
                and instrument_id is not None
                and instrument_id in quant_universe.index
            ):
                factor_scores = self.quant_model.score(quant_universe)
                quant_canon = adapt_quant_result(
                    sym,
                    factor_scores,
                    row_index=instrument_id,
                    regime=regime_dict,
                    data_timestamp=latest_ts,
                )
            else:
                quant_canon = adapt_quant_result(
                    sym, None, regime=regime_dict, data_timestamp=latest_ts
                )
            component_status["quant"] = (
                "insufficient_evidence" if quant_canon.insufficient_evidence else "ok"
            )
        except Exception as exc:
            logger.error("Quant engine failed", symbol=sym, error=str(exc))
            quant_canon = unavailable_analysis_result(
                symbol=sym,
                component="quant",
                reason=f"Quant engine error: {exc}",
                methodology_version="quant-v1.0",
                data_timestamp=latest_ts,
            )
            component_status["quant"] = "error"

        # 5. Independent Risk Engine (whole-share probe under PAPER INR 5,000 capital)
        try:
            atr_14 = tech_raw.indicators.get("atr_14") if tech_raw is not None else None
            stop_loss = None
            if current_price is not None and current_price > 0:
                if atr_14 is not None and current_price > 2.0 * atr_14:
                    stop_loss = round(current_price - 2.0 * atr_14, 4)
                else:
                    stop_loss = round(current_price * 0.95, 4)

            risk_check = self.risk_engine.validate_trade(
                portfolio_value=settings.initial_capital,
                cash_balance=settings.initial_capital,
                entry_price=current_price or 0.0,
                stop_loss=stop_loss,
                quantity=1,
                sector=sector,
                data_age_days=data_age_days,
                is_suspended=not is_active,
                avg_daily_volume=avg_vol_20,
            )
            risk_canon = adapt_risk_result(
                sym,
                check_result=risk_check,
                data_timestamp=latest_ts,
                provenance={"capital_inr": settings.initial_capital, "probe_quantity": 1},
            )
            component_status["risk"] = (
                "insufficient_evidence"
                if risk_canon.insufficient_evidence
                else "ok"
                if risk_check.passed
                else "rejected"
            )
        except Exception as exc:
            logger.error("Risk engine failed", symbol=sym, error=str(exc))
            risk_canon = unavailable_analysis_result(
                symbol=sym,
                component="risk",
                reason=f"Risk engine error: {exc}",
                methodology_version="risk-v1.0",
                data_timestamp=latest_ts,
            )
            component_status["risk"] = "error"

        # 6. Composite Scorer (never pass 0.0 for an insufficient/errored engine!)
        component_map = {
            "technical": tech_canon,
            "fundamental": fund_canon,
            "sentiment": sent_canon,
            "quant": quant_canon,
            "risk": risk_canon,
        }

        core_coverages = [
            tech_canon.data_coverage,
            fund_canon.data_coverage,
            sent_canon.data_coverage,
            quant_canon.data_coverage,
        ]
        overall_coverage = round(sum(core_coverages) / len(core_coverages), 4)
        liquidity_ok = avg_vol_20 is not None and avg_vol_20 >= 10_000.0
        pledge_pct = fund_raw.metrics.get("promoter_pledge_pct") if fund_raw else None
        gov_warn = pledge_pct is not None and pledge_pct > 20.0

        try:
            comp_raw = self.composite_scorer.score(
                symbol=sym,
                fundamental_score=fund_canon.score,
                technical_score=tech_canon.score,
                ml_score=None,
                sentiment_score=sent_canon.score,
                quality_score=quant_canon.score,
                fundamental_evidence=fund_canon.evidence,
                technical_evidence=tech_canon.evidence,
                is_suspended=not is_active,
                has_stale_data=has_stale_data,
                liquidity_ok=liquidity_ok,
                governance_warning=gov_warn,
                data_coverage=overall_coverage,
                sentiment_evidence=sent_canon.evidence,
                quality_evidence=quant_canon.evidence,
            )
            comp_canon = adapt_composite_result(
                comp_raw,
                data_timestamp=latest_ts,
                provenance={
                    "component_status": component_status,
                    "source": source,
                    "retrieved_at": retrieved_at,
                    "provider_is_official_feed": provider_is_official_feed,
                },
            )
            if avg_vol_20 is None:
                comp_canon.warnings.append(
                    "20-day average volume unavailable; liquidity gate treated as failed"
                )
        except Exception as exc:
            logger.error("Composite scorer failed", symbol=sym, error=str(exc))
            comp_canon = unavailable_analysis_result(
                symbol=sym,
                component="composite",
                reason=f"Composite scorer error: {exc}",
                methodology_version="composite-v1.0",
                data_timestamp=latest_ts,
            )

        # Aggregate deduplicated warnings & missing fields across components
        all_warnings = list(dict.fromkeys(
            warnings
            + comp_canon.warnings
            + tech_canon.warnings
            + fund_canon.warnings
            + sent_canon.warnings
            + quant_canon.warnings
            + risk_canon.warnings
        ))
        all_missing = list(dict.fromkeys(
            comp_canon.missing_fields
            + [f"technical.{m}" for m in tech_canon.missing_fields]
            + [f"fundamental.{m}" for m in fund_canon.missing_fields]
            + [f"sentiment.{m}" for m in sent_canon.missing_fields]
            + [f"quant.{m}" for m in quant_canon.missing_fields]
            + [f"risk.{m}" for m in risk_canon.missing_fields]
        ))

        scores = {
            "fundamental_score": fund_canon.score,
            "technical_score": tech_canon.score,
            "ml_score": None,
            "sentiment_score": sent_canon.score,
            "quality_score": quant_canon.score,
            "composite_score": comp_canon.score,
        }

        dq_summary = _sanitize_json_value({
            **(comp_canon.provenance.get("data_quality") or {}),
            "data_coverage": overall_coverage,
            "insufficient_evidence": comp_canon.insufficient_evidence,
            "missing_fields": all_missing,
            "component_status": component_status,
            "data_age_days": data_age_days,
            "data_timestamp": latest_ts,
            "retrieved_at": retrieved_at,
            "provider_is_official_feed": provider_is_official_feed,
            "methodology_version": comp_canon.methodology_version,
            "source": source,
        })

        return AnalysisBundle(
            instrument_id=instrument_id,
            symbol=sym,
            exchange=exch,
            analysis_date=latest_bar_date,
            current_price=current_price,
            scores=scores,
            decision=comp_canon.decision or "INSUFFICIENT_EVIDENCE",
            trend=tech_raw.signals.get("trend") if tech_raw is not None else None,
            momentum=(
                tech_raw.signals.get("rsi_zone") if tech_raw is not None else None
            ),
            volatility_regime=(
                _volatility_regime_label(tech_canon.metrics) if tech_canon.metrics else None
            ),
            technical_indicators=tech_canon.metrics,
            fundamental_metrics=fund_canon.metrics,
            evidence=comp_canon.evidence,
            vetoes=list(comp_canon.provenance.get("vetoes") or []),
            warnings=all_warnings,
            missing_fields=all_missing,
            data_coverage=overall_coverage,
            insufficient_evidence=comp_canon.insufficient_evidence,
            data_quality=dq_summary,
            risk_warnings=list(risk_canon.warnings),
            persisted=False,
            source=source,
            methodology_version=comp_canon.methodology_version,
            canonical=comp_canon,
            components=component_map,
        )

    async def persist_bundle(self, db: AsyncSession, bundle: AnalysisBundle) -> AnalysisBundle:
        """Atomically upsert `StockAnalysis` for `(instrument_id, analysis_date)`."""
        if bundle.instrument_id is None:
            return bundle

        decision_enum = Decision(bundle.decision)
        evidence_payload = _sanitize_json_value({
            "items": bundle.evidence,
            "canonical": bundle.canonical.model_dump(),
            "components": {k: v.model_dump() for k, v in bundle.components.items()},
            "warnings": bundle.warnings,
            "vetoes": bundle.vetoes,
            "risk_warnings": bundle.risk_warnings,
            "technical_indicators": bundle.technical_indicators,
            "fundamental_metrics": bundle.fundamental_metrics,
            "trend": bundle.trend,
            "momentum": bundle.momentum,
            "volatility_regime": bundle.volatility_regime,
            "current_price": bundle.current_price,
            "exchange": bundle.exchange,
            "symbol": bundle.symbol,
            "source": bundle.source,
        })

        values = {
            "instrument_id": bundle.instrument_id,
            "analysis_date": bundle.analysis_date,
            "fundamental_score": bundle.scores["fundamental_score"],
            "technical_score": bundle.scores["technical_score"],
            "ml_score": bundle.scores["ml_score"],
            "sentiment_score": bundle.scores["sentiment_score"],
            "quality_score": bundle.scores["quality_score"],
            "composite_score": bundle.scores["composite_score"],
            "decision": decision_enum,
            "data_quality": bundle.data_quality,
            "evidence": evidence_payload,
        }

        try:
            stmt = pg_insert(StockAnalysis).values(**values).on_conflict_do_update(
                index_elements=["instrument_id", "analysis_date"],
                set_={
                    "fundamental_score": values["fundamental_score"],
                    "technical_score": values["technical_score"],
                    "ml_score": values["ml_score"],
                    "sentiment_score": values["sentiment_score"],
                    "quality_score": values["quality_score"],
                    "composite_score": values["composite_score"],
                    "decision": values["decision"],
                    "data_quality": values["data_quality"],
                    "evidence": values["evidence"],
                },
            )
            await db.execute(stmt)
            await db.flush()
            bundle.persisted = True
            return bundle
        except SQLAlchemyError as exc:
            await db.rollback()
            logger.error("Failed to persist stock_analysis", symbol=bundle.symbol, error=str(exc))
            raise PersistenceError("Database persistence failed") from exc

    async def analyze_and_persist(
        self,
        db: AsyncSession,
        symbol: str,
        exchange: str = "NSE",
        *,
        provider: MarketDataProvider | None = None,
        allow_provider_fallback: bool | None = None,
        reference_date: date | None = None,
    ) -> AnalysisBundle:
        """Load context, run engines, and persist analysis when instrument is registered."""
        ctx = await self._load_data_context(
            db,
            symbol,
            exchange,
            provider=provider,
            allow_provider_fallback=allow_provider_fallback,
            reference_date=reference_date,
        )
        instrument: Instrument | None = ctx["instrument"]
        bundle = self.run_engines(
            symbol=symbol,
            exchange=exchange,
            price_df=ctx["price_df"],
            financials=ctx["financials"],
            sector=instrument.sector or "" if instrument else "",
            benchmark_df=ctx["benchmark_df"],
            news_headlines=ctx["news_headlines"],
            quant_universe=ctx["quant_universe"],
            instrument_id=instrument.id if instrument else None,
            is_active=instrument.active if instrument else True,
            source=ctx["source"],
            retrieved_at=ctx["retrieved_at"],
            provider_is_official_feed=ctx["provider_is_official_feed"],
            reference_date=reference_date,
            context_warnings=ctx["warnings"],
        )
        if instrument is not None:
            await self.persist_bundle(db, bundle)
        return bundle

    async def get_persisted_analysis(
        self,
        db: AsyncSession,
        symbol: str,
        exchange: str = "NSE",
        analysis_date: date | None = None,
    ) -> AnalysisBundle | None:
        """Retrieve a persisted `StockAnalysis` and restore canonical contracts."""
        try:
            instrument = await self._resolve_instrument(db, symbol, exchange)
            if instrument is None:
                return None

            stmt = select(StockAnalysis).where(StockAnalysis.instrument_id == instrument.id)
            if analysis_date is not None:
                stmt = stmt.where(StockAnalysis.analysis_date == analysis_date)
            else:
                stmt = stmt.order_by(StockAnalysis.analysis_date.desc()).limit(1)

            row = (await db.execute(stmt)).scalar_one_or_none()
            if row is None:
                return None
        except SQLAlchemyError as exc:
            logger.error("Failed to retrieve persisted analysis", symbol=symbol, error=str(exc))
            raise PersistenceError("Database retrieval failed") from exc

        ev_blob = row.evidence or {}
        dq_blob = row.data_quality or {}
        dec_str = (
            row.decision.value
            if isinstance(row.decision, Decision)
            else (str(row.decision) if row.decision is not None else "INSUFFICIENT_EVIDENCE")
        )

        canonical_raw = ev_blob.get("canonical")
        if isinstance(canonical_raw, dict):
            canonical = AnalysisResult.model_validate(canonical_raw)
        else:
            legacy_insufficient = bool(
                dq_blob.get("insufficient_evidence", False)
                or dec_str == "INSUFFICIENT_EVIDENCE"
            )
            legacy_score = (
                None if legacy_insufficient else _to_finite_float(row.composite_score)
            )
            if not legacy_insufficient and legacy_score is None:
                legacy_insufficient = True
            canonical = AnalysisResult(
                symbol=symbol.upper(),
                component="composite",
                score=legacy_score,
                signals=[],
                evidence=ev_blob.get("items", []),
                warnings=ev_blob.get("warnings", []),
                data_timestamp=dq_blob.get("data_timestamp") or _date_to_utc_iso(row.analysis_date),
                data_coverage=dq_blob.get("data_coverage", 0.0),
                methodology_version=dq_blob.get("methodology_version", "composite-v1.0"),
                insufficient_evidence=legacy_insufficient,
                missing_fields=dq_blob.get("missing_fields", []),
                decision=dec_str,
            )

        comp_raw = ev_blob.get("components") or {}
        components = {
            k: AnalysisResult.model_validate(v)
            for k, v in comp_raw.items()
            if isinstance(v, dict)
        }

        return AnalysisBundle(
            instrument_id=row.instrument_id,
            symbol=symbol.upper(),
            exchange=exchange.upper(),
            analysis_date=row.analysis_date,
            current_price=_to_finite_float(ev_blob.get("current_price")),
            scores={
                "fundamental_score": row.fundamental_score,
                "technical_score": row.technical_score,
                "ml_score": row.ml_score,
                "sentiment_score": row.sentiment_score,
                "quality_score": row.quality_score,
                "composite_score": row.composite_score,
            },
            decision=dec_str,
            trend=ev_blob.get("trend"),
            momentum=ev_blob.get("momentum"),
            volatility_regime=ev_blob.get("volatility_regime"),
            technical_indicators=ev_blob.get("technical_indicators", {}),
            fundamental_metrics=ev_blob.get("fundamental_metrics", {}),
            evidence=ev_blob.get("items", []),
            vetoes=ev_blob.get("vetoes", []),
            warnings=ev_blob.get("warnings", []),
            missing_fields=dq_blob.get("missing_fields", []),
            data_coverage=float(dq_blob.get("data_coverage", 0.0)),
            insufficient_evidence=bool(dq_blob.get("insufficient_evidence", False)),
            data_quality=dq_blob,
            risk_warnings=ev_blob.get("risk_warnings", []),
            persisted=True,
            source=ev_blob.get("source") or dq_blob.get("source") or "postgresql",
            methodology_version=dq_blob.get("methodology_version", canonical.methodology_version),
            canonical=canonical,
            components=components,
        )

    async def get_technical_only(
        self,
        db: AsyncSession,
        symbol: str,
        exchange: str = "NSE",
        *,
        provider: MarketDataProvider | None = None,
        allow_provider_fallback: bool | None = None,
    ) -> dict[str, Any]:
        ctx = await self._load_data_context(
            db,
            symbol,
            exchange,
            provider=provider,
            allow_provider_fallback=allow_provider_fallback,
            include_fundamentals=False,
            include_news=False,
            include_quant=False,
        )
        price_df = ctx["price_df"]
        bench_df = ctx["benchmark_df"]
        res = self.tech_analyzer.analyze(
            price_df,
            symbol=symbol.upper(),
            benchmark_df=bench_df if not bench_df.empty else None,
        )
        latest_ts = _date_to_utc_iso(_normalize_date(res.data_timestamp))
        canon = adapt_technical_result(
            res,
            data_timestamp=latest_ts,
            provenance={
                "source": ctx["source"],
                "retrieved_at": ctx["retrieved_at"],
                "provider_is_official_feed": ctx["provider_is_official_feed"],
            },
        )
        canon.warnings.extend(w for w in ctx["warnings"] if w not in canon.warnings)
        dq = {
            **res.data_quality,
            "source": ctx["source"],
            "retrieved_at": ctx["retrieved_at"],
            "provider_is_official_feed": ctx["provider_is_official_feed"],
        }
        return {
            "symbol": canon.symbol,
            "exchange": exchange.upper(),
            "component": canon.component,
            "score": canon.score,
            "score_breakdown": res.score_breakdown,
            "indicators": canon.metrics,
            "trend": res.signals.get("trend"),
            "momentum": res.signals.get("rsi_zone"),
            "volatility_regime": _volatility_regime_label(canon.metrics),
            "signals": canon.signals,
            "evidence": canon.evidence,
            "warnings": canon.warnings,
            "missing_fields": canon.missing_fields,
            "data_coverage": canon.data_coverage,
            "insufficient_evidence": canon.insufficient_evidence,
            "data_timestamp": canon.data_timestamp,
            "data_quality": dq,
            "methodology_version": canon.methodology_version,
            "canonical": canon,
            "source": ctx["source"],
        }

    async def get_fundamental_only(
        self,
        db: AsyncSession,
        symbol: str,
        exchange: str = "NSE",
        *,
        provider: MarketDataProvider | None = None,
        allow_provider_fallback: bool | None = None,
    ) -> dict[str, Any]:
        financials: list[dict[str, Any]] = []
        sector = ""
        source = "postgresql"
        extra_warnings: list[str] = []
        retrieved_at_iso: str | None = None
        provider_is_official_feed: bool | None = None

        try:
            instrument = await self._resolve_instrument(db, symbol, exchange)
            if instrument is not None:
                sector = instrument.sector or ""
                financials, fund_warnings = await self._load_db_fundamentals_with_warnings(
                    db, instrument.id
                )
                extra_warnings.extend(w for w in fund_warnings if w not in extra_warnings)
        except SQLAlchemyError as exc:
            logger.error("Failed to load DB fundamentals", symbol=symbol, error=str(exc))
            raise PersistenceError("Database query failed") from exc

        if not financials:
            can_fallback, block_reason = self._resolve_provider_fallback(allow_provider_fallback)
            if not can_fallback:
                if instrument is None:
                    raise DataNotFoundError(
                        f"Instrument {symbol.upper()} ({exchange.upper()}) not found in DB; {block_reason}"
                    )
                extra_warnings.append(
                    f"No fundamental data in DB for {symbol.upper()}; {block_reason}"
                )
            else:
                prov = provider or get_registry().get_primary()
                prov_info = prov.get_provider_info()
                prov_name = prov_info.name
                source = prov_name
                provider_is_official_feed = bool(prov_info.is_official_feed)
                retrieved_at_iso = datetime.now(UTC).isoformat()
                if not hasattr(prov, "get_stock_info"):
                    raise DataNotFoundError(f"Fundamental data unavailable for {symbol.upper()}")
                try:
                    info = await asyncio.to_thread(
                        prov.get_stock_info, symbol.upper(), exchange.upper()
                    )
                except Exception as exc:
                    logger.warning(
                        "Fundamental provider fetch failed",
                        symbol=symbol.upper(),
                        provider=prov_name,
                        error=str(exc),
                    )
                    raise ProviderFetchError(
                        f"Fundamental provider unavailable for {symbol.upper()}"
                    ) from exc
                if isinstance(info, dict) and info.get("error"):
                    logger.warning(
                        "Fundamental provider returned error",
                        symbol=symbol.upper(),
                        provider=prov_name,
                        error=str(info["error"]),
                    )
                    raise ProviderFetchError(
                        f"Fundamental provider unavailable for {symbol.upper()}"
                    )
                if isinstance(info, dict):
                    sector = sector or str(info.get("sector") or "")
                    mapped = _yahoo_info_to_fundamental_dict(info, provider_name=prov_name)
                    if any(v is not None for v in mapped.values()):
                        financials = [mapped]
                if not provider_is_official_feed:
                    extra_warnings.append(
                        f"Data sourced from unofficial fallback provider ({prov_name}) "
                        f"retrieved at {retrieved_at_iso}; not an official exchange feed and "
                        "excluded from production readiness"
                    )
                if not financials:
                    extra_warnings.append("No fundamental metrics available from DB or provider")

        res = self.fund_analyzer.analyze(financials, symbol=symbol.upper(), sector=sector)
        fund_ts = _date_to_utc_iso(res.data_timestamp)
        canon = adapt_fundamental_result(
            res,
            data_timestamp=fund_ts,
            provenance={
                "source": source,
                "retrieved_at": retrieved_at_iso,
                "provider_is_official_feed": provider_is_official_feed,
            },
        )
        canon.warnings.extend(w for w in extra_warnings if w not in canon.warnings)
        dq = {
            **res.data_quality,
            "source": source,
            "retrieved_at": retrieved_at_iso,
            "provider_is_official_feed": provider_is_official_feed,
        }

        return {
            "symbol": canon.symbol,
            "exchange": exchange.upper(),
            "component": canon.component,
            "score": canon.score,
            "breakdown": res.score_breakdown,
            "piotroski_score": res.piotroski_score,
            "piotroski_f_score": res.piotroski_score,
            "altman_z": canon.provenance.get("altman_z"),
            "metrics": canon.metrics,
            "signals": canon.signals,
            "evidence": canon.evidence,
            "warnings": canon.warnings,
            "missing_metrics": res.missing_metrics,
            "missing_fields": canon.missing_fields,
            "data_coverage": canon.data_coverage,
            "insufficient_evidence": canon.insufficient_evidence,
            "data_timestamp": canon.data_timestamp,
            "data_quality": dq,
            "methodology_version": canon.methodology_version,
            "canonical": canon,
            "source": source,
        }


def bundle_to_response_dict(bundle: AnalysisBundle) -> dict[str, Any]:
    """Serialize `AnalysisBundle` to API response payload."""
    return {
        "instrument_id": bundle.instrument_id,
        "symbol": bundle.symbol,
        "exchange": bundle.exchange,
        "analysis_date": bundle.analysis_date,
        "current_price": bundle.current_price,
        "scores": bundle.scores,
        "decision": bundle.decision,
        "trend": bundle.trend,
        "momentum": bundle.momentum,
        "volatility_regime": bundle.volatility_regime,
        "technical_indicators": bundle.technical_indicators,
        "fundamental_metrics": bundle.fundamental_metrics,
        "evidence": bundle.evidence,
        "vetoes": bundle.vetoes,
        "warnings": bundle.warnings,
        "missing_fields": bundle.missing_fields,
        "data_coverage": bundle.data_coverage,
        "insufficient_evidence": bundle.insufficient_evidence,
        "data_quality": bundle.data_quality,
        "risk_warnings": bundle.risk_warnings,
        "persisted": bundle.persisted,
        "source": bundle.source,
        "methodology_version": bundle.methodology_version,
        "canonical": bundle.canonical,
        "components": bundle.components,
    }


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()
