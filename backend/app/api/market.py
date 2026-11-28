"""
ArthNex AI — Market Data API Router
"""
from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, date, datetime

import structlog
from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.schemas import InstrumentSearchItem, MarketOverview
from backend.app.config import Environment, settings
from backend.app.core.dependencies import get_current_user
from backend.app.core.market_calendar import IndianMarketCalendar
from backend.app.data.providers.registry import get_registry
from backend.app.database.models.instrument import (
    Exchange,
    ExchangeListing,
    Instrument,
    MarketCapCategory,
)
from backend.app.database.models.market_data import MarketIndex, MarketPrice
from backend.app.database.models.user import User
from backend.app.database.session import get_db

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/market", tags=["Market Data"])
calendar = IndianMarketCalendar()
_SYMBOL_PATH = Path(..., min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._&-]+$")


async def _latest_index_summary_from_db(
    db: AsyncSession, display_name: str, db_names: list[str]
) -> tuple[dict | None, str | None]:
    stmt = (
        select(MarketIndex)
        .where(MarketIndex.name.in_(db_names))
        .order_by(MarketIndex.date.desc())
        .limit(2)
    )
    rows = (await db.execute(stmt)).scalars().all()
    if not rows:
        return None, None
    last = rows[0]
    prev = rows[1] if len(rows) > 1 else last
    prev_close = float(prev.close)
    last_close = float(last.close)
    change = round(last_close - prev_close, 2)
    change_pct = round(((last_close / prev_close) - 1.0) * 100.0, 2) if prev_close else 0.0
    retrieved_iso = (
        last.retrieved_at.astimezone(UTC).isoformat()
        if last.retrieved_at is not None
        else None
    )
    return (
        {
            "name": display_name,
            "close": last_close,
            "change": change,
            "change_pct": change_pct,
            "date": last.date.isoformat(),
        },
        retrieved_iso,
    )


def _index_summary_from_df(display_name: str, df) -> dict | None:
    if df is None or df.empty:
        return None
    last = df.iloc[-1]
    prev = df.iloc[-2] if len(df) > 1 else last
    prev_close = float(prev["close"])
    last_close = float(last["close"])
    return {
        "name": display_name,
        "close": last_close,
        "change": round(last_close - prev_close, 2),
        "change_pct": round(((last_close / prev_close) - 1.0) * 100.0, 2) if prev_close else 0.0,
        "date": str(last.get("date", "")),
    }


def _fallback_block_reason() -> str:
    if settings.app_env == Environment.PRODUCTION:
        return "External market-data providers are unconditionally blocked in production"
    if not settings.yfinance_enabled:
        return "External market-data providers are disabled (yfinance_enabled=False)"
    return "External provider fallback is disabled by default (analysis_allow_provider_fallback=False)"


@router.get("/overview", response_model=MarketOverview)
async def market_overview(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Market summary from PostgreSQL, with optional non-production fallback."""
    warnings: list[str] = []
    sources: list[str] = []
    retrieved_timestamps: list[str] = []
    is_official: bool | None = None

    try:
        nifty_data, nifty_ret = await _latest_index_summary_from_db(
            db, "NIFTY 50", ["NIFTY 50", "NIFTY_50", "^NSEI"]
        )
        sensex_data, sensex_ret = await _latest_index_summary_from_db(
            db, "SENSEX", ["SENSEX", "^BSESN"]
        )
    except SQLAlchemyError as exc:
        logger.error("Failed to query DB market indices", error=str(exc))
        raise HTTPException(status_code=500, detail="Internal database error") from exc

    if nifty_data is not None or sensex_data is not None:
        sources.append("postgresql")
    if nifty_ret:
        retrieved_timestamps.append(nifty_ret)
    if sensex_ret:
        retrieved_timestamps.append(sensex_ret)

    if nifty_data is None or sensex_data is None:
        if settings.is_external_provider_permitted:
            provider = get_registry().get_primary()
            prov_info = provider.get_provider_info()
            now_iso = datetime.now(UTC).isoformat()
            used_fallback = False
            if nifty_data is None:
                try:
                    nifty_df = await asyncio.to_thread(provider.get_index_data, "NIFTY_50")
                    nifty_data = _index_summary_from_df("NIFTY 50", nifty_df)
                    if nifty_data is not None:
                        used_fallback = True
                except Exception as exc:
                    logger.warning("NIFTY_50 provider fallback failed", error=str(exc))
                    warnings.append("NIFTY 50 external fallback unavailable")
            if sensex_data is None:
                try:
                    sensex_df = await asyncio.to_thread(provider.get_index_data, "SENSEX")
                    sensex_data = _index_summary_from_df("SENSEX", sensex_df)
                    if sensex_data is not None:
                        used_fallback = True
                except Exception as exc:
                    logger.warning("SENSEX provider fallback failed", error=str(exc))
                    warnings.append("SENSEX external fallback unavailable")
            if used_fallback:
                sources.append(prov_info.name)
                retrieved_timestamps.append(now_iso)
                is_official = bool(prov_info.is_official_feed)
                if not is_official:
                    warnings.append(
                        f"Index data includes unofficial fallback provider ({prov_info.name}) "
                        f"retrieved at {now_iso}; excluded from production readiness"
                    )
        else:
            warnings.append(
                f"Missing DB index history; {_fallback_block_reason()}"
            )

    return MarketOverview(
        nifty_50=nifty_data,
        sensex=sensex_data,
        market_status=calendar.market_status(),
        source=" + ".join(sources) if sources else "postgresql",
        is_official_feed=is_official,
        retrieved_at=max(retrieved_timestamps) if retrieved_timestamps else None,
        warnings=warnings,
        timestamp=datetime.now(UTC),
    )


@router.get("/instruments/{symbol}/history")
async def instrument_history(
    symbol: str = _SYMBOL_PATH,
    exchange: str = Query("NSE", pattern="^(NSE|BSE)$"),
    start_date: date | None = None,
    end_date: date | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fetch historical OHLCV data DB-first, blocking implicit external fetches by default."""
    sym = symbol.upper()
    exch = exchange.upper()

    try:
        exch_enum = Exchange(exch)
        inst_stmt = (
            select(Instrument)
            .join(ExchangeListing, ExchangeListing.instrument_id == Instrument.id)
            .where(ExchangeListing.symbol == sym, ExchangeListing.exchange == exch_enum)
        )
        instrument = (await db.execute(inst_stmt)).scalar_one_or_none()
        db_rows: Sequence[MarketPrice] = []
        if instrument is not None:
            price_stmt = select(MarketPrice).where(MarketPrice.instrument_id == instrument.id)
            if start_date is not None:
                price_stmt = price_stmt.where(MarketPrice.trading_date >= start_date)
            if end_date is not None:
                price_stmt = price_stmt.where(MarketPrice.trading_date <= end_date)
            price_stmt = price_stmt.order_by(MarketPrice.trading_date.asc())
            db_rows = (await db.execute(price_stmt)).scalars().all()
    except SQLAlchemyError as exc:
        logger.error("Failed to query DB price history", symbol=sym, error=str(exc))
        raise HTTPException(status_code=500, detail="Internal database error") from exc

    if db_rows:
        records = [
            {
                "date": r.trading_date.isoformat(),
                "open": float(r.open),
                "high": float(r.high),
                "low": float(r.low),
                "close": float(r.close),
                "volume": int(r.volume),
            }
            for r in db_rows
        ]
        retrieved_vals = [
            r.retrieved_at.astimezone(UTC).isoformat()
            for r in db_rows
            if r.retrieved_at is not None
        ]
        return {
            "symbol": sym,
            "exchange": exch,
            "source": "postgresql",
            "is_official_feed": None,
            "retrieved_at": max(retrieved_vals) if retrieved_vals else None,
            "count": len(records),
            "data": records[-500:],
        }

    if not settings.is_external_provider_permitted:
        raise HTTPException(
            status_code=404,
            detail=f"No historical price data in DB for {sym} ({exch}); {_fallback_block_reason()}",
        )

    registry = get_registry()
    provider = registry.get_primary()
    prov_info = provider.get_provider_info()
    try:
        df = await asyncio.to_thread(
            provider.get_historical_prices, sym, exch, start_date, end_date
        )
    except Exception as exc:
        logger.warning("Market history provider error", symbol=sym, provider=prov_info.name, error=str(exc))
        raise HTTPException(status_code=502, detail="Upstream market data provider unavailable") from exc

    if df is None or df.empty:
        raise HTTPException(status_code=404, detail=f"No data found for {sym} ({exch})")

    retrieved_at_iso = datetime.now(UTC).isoformat()
    if "retrieved_at" in df.columns and not df["retrieved_at"].dropna().empty:
        raw_ret = df["retrieved_at"].dropna().iloc[-1]
        if isinstance(raw_ret, datetime):
            dt = raw_ret if raw_ret.tzinfo is not None else raw_ret.replace(tzinfo=UTC)
            retrieved_at_iso = dt.astimezone(UTC).isoformat()

    records = []
    for _, row in df.iterrows():
        records.append({
            "date": str(row.get("date", "")),
            "open": float(row.get("open", 0)),
            "high": float(row.get("high", 0)),
            "low": float(row.get("low", 0)),
            "close": float(row.get("close", 0)),
            "volume": int(row.get("volume", 0)),
        })

    return {
        "symbol": sym,
        "exchange": exch,
        "source": prov_info.name,
        "is_official_feed": bool(prov_info.is_official_feed),
        "retrieved_at": retrieved_at_iso,
        "disclaimer": (
            f"Research data from {prov_info.name}. Not an official exchange feed; "
            "excluded from production readiness."
        ),
        "count": len(records),
        "data": records[-500:],  # Return last 500 bars max
    }


@router.get("/instruments", response_model=list[InstrumentSearchItem])
async def search_instruments(
    query: str = Query("", max_length=64),
    exchange: str | None = Query(None, pattern="^(NSE|BSE)$"),
    limit: int = Query(25, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Search registered active DB instruments by symbol, company name, or ISIN."""
    stmt = (
        select(ExchangeListing, Instrument)
        .join(Instrument, Instrument.id == ExchangeListing.instrument_id)
        .where(Instrument.active.is_(True))
    )
    if exchange is not None:
        stmt = stmt.where(ExchangeListing.exchange == Exchange(exchange.upper()))
    clean_q = query.strip()
    if clean_q:
        pattern = f"%{clean_q}%"
        stmt = stmt.where(
            or_(
                ExchangeListing.symbol.ilike(pattern),
                Instrument.company_name.ilike(pattern),
                Instrument.isin.ilike(pattern),
            )
        )
    stmt = stmt.order_by(ExchangeListing.symbol.asc(), ExchangeListing.exchange.asc()).limit(limit)

    try:
        rows = (await db.execute(stmt)).all()
    except SQLAlchemyError as exc:
        logger.error("Failed to search DB instruments", error=str(exc))
        raise HTTPException(status_code=500, detail="Internal database error") from exc

    results: list[InstrumentSearchItem] = []
    for listing, inst in rows:
        exch_str = (
            listing.exchange.value
            if isinstance(listing.exchange, Exchange)
            else str(listing.exchange)
        )
        mcap_str = (
            inst.market_cap_category.value
            if isinstance(inst.market_cap_category, MarketCapCategory)
            else (
                str(inst.market_cap_category)
                if inst.market_cap_category is not None
                else None
            )
        )
        results.append(
            InstrumentSearchItem(
                instrument_id=inst.id,
                symbol=listing.symbol,
                exchange=exch_str,
                segment=listing.segment or "EQ",
                isin=inst.isin,
                company_name=inst.company_name,
                sector=inst.sector,
                market_cap_category=mcap_str,
            )
        )
    return results


@router.get("/indices")
async def list_indices(user: User = Depends(get_current_user)):
    """List tracked market indices."""
    return {
        "indices": [
            {"name": "NIFTY 50", "symbol": "^NSEI"},
            {"name": "SENSEX", "symbol": "^BSESN"},
            {"name": "NIFTY BANK", "symbol": "^NSEBANK"},
            {"name": "NIFTY IT", "symbol": "^CNXIT"},
            {"name": "INDIA VIX", "symbol": "^INDIAVIX"},
        ]
    }


@router.get("/calendar")
async def market_calendar_status(user: User = Depends(get_current_user)):
    """Current market calendar status."""
    return calendar.market_status()
