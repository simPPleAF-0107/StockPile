"""
ArthNex AI — Market Data API Router
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from backend.app.api.schemas import HealthResponse, InstrumentSummary, MarketOverview, PriceBar
from backend.app.core.dependencies import get_current_user
from backend.app.core.market_calendar import IndianMarketCalendar
from backend.app.data.providers.registry import get_registry
from backend.app.database.models.user import User

router = APIRouter(prefix="/market", tags=["Market Data"])
calendar = IndianMarketCalendar()


@router.get("/overview", response_model=MarketOverview)
async def market_overview(user: User = Depends(get_current_user)):
    """Market summary: indices, status, regime."""
    registry = get_registry()
    provider = registry.get_primary()

    nifty_data, sensex_data = None, None
    try:
        nifty_df = provider.get_index_data("NIFTY_50")
        if not nifty_df.empty:
            last = nifty_df.iloc[-1]
            prev = nifty_df.iloc[-2] if len(nifty_df) > 1 else last
            nifty_data = {
                "name": "NIFTY 50",
                "close": float(last["close"]),
                "change": round(float(last["close"] - prev["close"]), 2),
                "change_pct": round(float((last["close"] / prev["close"] - 1) * 100), 2),
            }
    except Exception:
        pass

    try:
        sensex_df = provider.get_index_data("SENSEX")
        if not sensex_df.empty:
            last = sensex_df.iloc[-1]
            prev = sensex_df.iloc[-2] if len(sensex_df) > 1 else last
            sensex_data = {
                "name": "SENSEX",
                "close": float(last["close"]),
                "change": round(float(last["close"] - prev["close"]), 2),
                "change_pct": round(float((last["close"] / prev["close"] - 1) * 100), 2),
            }
    except Exception:
        pass

    return MarketOverview(
        nifty_50=nifty_data,
        sensex=sensex_data,
        market_status=calendar.market_status(),
        timestamp=datetime.now(timezone.utc),
    )


@router.get("/instruments/{symbol}/history")
async def instrument_history(
    symbol: str,
    exchange: str = Query("NSE", pattern="^(NSE|BSE)$"),
    start_date: date | None = None,
    end_date: date | None = None,
    user: User = Depends(get_current_user),
):
    """Fetch historical OHLCV data for a symbol."""
    registry = get_registry()
    provider = registry.get_primary()

    try:
        df = provider.get_historical_prices(symbol, exchange, start_date, end_date)
    except Exception as e:
        raise HTTPException(502, f"Data provider error: {e}")

    if df.empty:
        raise HTTPException(404, f"No data found for {symbol}")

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
        "symbol": symbol,
        "exchange": exchange,
        "source": "yfinance",
        "disclaimer": "Research data only. Not an official exchange feed.",
        "count": len(records),
        "data": records[-500:],  # Return last 500 bars max
    }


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
