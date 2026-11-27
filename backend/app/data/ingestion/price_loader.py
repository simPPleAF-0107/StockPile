"""
ArthNex AI — Price Data Loader

Fetches historical OHLCV data from Yahoo Finance and stores it in the database.
Supports initial bulk loading and incremental daily updates.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Optional

import numpy as np
import pandas as pd

from backend.app.config import settings
from backend.app.database.session import SyncSessionFactory
from backend.app.database.models.instrument import Exchange, ExchangeListing, Instrument
from backend.app.database.models.market_data import DailyReturn, MarketPrice

logger = logging.getLogger(__name__)


def yahoo_symbol(symbol: str, exchange: Exchange) -> str:
    """Convert to Yahoo Finance ticker format."""
    suffix = ".NS" if exchange == Exchange.NSE else ".BO"
    return f"{symbol}{suffix}"


def fetch_ohlcv(
    symbol: str,
    exchange: Exchange,
    start: Optional[date] = None,
    end: Optional[date] = None,
    period: str = "2y",
) -> Optional[pd.DataFrame]:
    """Fetch OHLCV data from Yahoo Finance.

    Returns DataFrame with columns: date, open, high, low, close, volume, adj_close
    """
    try:
        import yfinance as yf
    except ImportError:
        logger.error("yfinance not installed")
        return None

    ticker = yahoo_symbol(symbol, exchange)

    try:
        t = yf.Ticker(ticker)
        if start and end:
            df = t.history(start=start.isoformat(), end=end.isoformat(), auto_adjust=False)
        else:
            df = t.history(period=period, auto_adjust=False)

        if df.empty:
            logger.warning(f"No data returned for {ticker}")
            return None

        df = df.reset_index()
        df.columns = [c.lower().replace(" ", "_") for c in df.columns]

        # Standardize columns
        result = pd.DataFrame({
            "date": pd.to_datetime(df["date"]).dt.date,
            "open": df["open"].round(2),
            "high": df["high"].round(2),
            "low": df["low"].round(2),
            "close": df["close"].round(2),
            "volume": df["volume"].astype(int),
            "adj_close": df.get("adj_close", df["close"]).round(2),
        })

        # Basic validation
        result = result.dropna(subset=["open", "high", "low", "close"])
        result = result[result["volume"] >= 0]
        result = result[result["high"] >= result["low"]]

        return result

    except Exception as e:
        logger.error(f"Failed to fetch {ticker}: {e}")
        return None


def load_prices_for_instrument(
    instrument_id: int,
    symbol: str,
    exchange: Exchange,
    start: Optional[date] = None,
    end: Optional[date] = None,
    period: str = "2y",
) -> int:
    """Fetch and store OHLCV data for a single instrument.

    Returns number of price records inserted.
    """
    df = fetch_ohlcv(symbol, exchange, start, end, period)
    if df is None or df.empty:
        return 0

    session = SyncSessionFactory()
    inserted = 0

    try:
        # Get existing dates to avoid duplicates
        existing_dates = set(
            row[0]
            for row in session.query(MarketPrice.trade_date)
            .filter(MarketPrice.instrument_id == instrument_id)
            .all()
        )

        for _, row in df.iterrows():
            trade_date = row["date"]
            if trade_date in existing_dates:
                continue

            price = MarketPrice(
                instrument_id=instrument_id,
                trade_date=trade_date,
                open=row["open"],
                high=row["high"],
                low=row["low"],
                close=row["close"],
                volume=row["volume"],
                adjusted_close=row["adj_close"],
                source="yahoo_finance",
            )
            session.add(price)
            inserted += 1

        if inserted > 0:
            session.commit()
            logger.info(f"{symbol}: Inserted {inserted} price records")

        # Compute daily returns
        _compute_daily_returns(session, instrument_id)

    except Exception as e:
        session.rollback()
        logger.error(f"Failed to store prices for {symbol}: {e}")
    finally:
        session.close()

    return inserted


def _compute_daily_returns(session, instrument_id: int):
    """Compute and store daily returns for an instrument."""
    prices = (
        session.query(MarketPrice)
        .filter(MarketPrice.instrument_id == instrument_id)
        .order_by(MarketPrice.trade_date)
        .all()
    )

    if len(prices) < 2:
        return

    # Delete existing returns and recompute
    session.query(DailyReturn).filter(
        DailyReturn.instrument_id == instrument_id
    ).delete()

    for i in range(1, len(prices)):
        prev_close = prices[i - 1].close
        curr_close = prices[i].close

        if prev_close and prev_close > 0:
            daily_ret = (curr_close - prev_close) / prev_close
            log_ret = np.log(curr_close / prev_close) if curr_close > 0 else None

            ret = DailyReturn(
                instrument_id=instrument_id,
                trade_date=prices[i].trade_date,
                daily_return=round(daily_ret, 6),
                log_return=round(log_ret, 6) if log_ret else None,
            )
            session.add(ret)

    session.commit()


def bulk_load_prices(
    symbols: Optional[list[str]] = None,
    exchange: Exchange = Exchange.NSE,
    period: str = "2y",
) -> dict:
    """Bulk-load prices for multiple instruments.

    If symbols is None, loads all instruments in the database.
    Returns dict with symbol -> records_inserted.
    """
    session = SyncSessionFactory()
    results = {}

    try:
        if symbols:
            listings = (
                session.query(ExchangeListing)
                .filter(
                    ExchangeListing.exchange == exchange,
                    ExchangeListing.symbol.in_(symbols),
                )
                .all()
            )
        else:
            listings = (
                session.query(ExchangeListing)
                .filter(ExchangeListing.exchange == exchange)
                .all()
            )

        logger.info(f"Loading prices for {len(listings)} instruments...")

        for listing in listings:
            count = load_prices_for_instrument(
                instrument_id=listing.instrument_id,
                symbol=listing.symbol,
                exchange=exchange,
                period=period,
            )
            results[listing.symbol] = count

    finally:
        session.close()

    total = sum(results.values())
    logger.info(f"Bulk load complete: {total} records across {len(results)} instruments")
    return results


def incremental_update(exchange: Exchange = Exchange.NSE) -> dict:
    """Update prices from last available date to today."""
    session = SyncSessionFactory()
    results = {}

    try:
        from sqlalchemy import func

        listings = (
            session.query(ExchangeListing)
            .filter(ExchangeListing.exchange == exchange)
            .all()
        )

        for listing in listings:
            last_date = (
                session.query(func.max(MarketPrice.trade_date))
                .filter(MarketPrice.instrument_id == listing.instrument_id)
                .scalar()
            )

            if last_date:
                start = last_date + timedelta(days=1)
            else:
                start = date.today() - timedelta(days=730)

            if start >= date.today():
                continue

            count = load_prices_for_instrument(
                instrument_id=listing.instrument_id,
                symbol=listing.symbol,
                exchange=exchange,
                start=start,
                end=date.today(),
            )
            if count > 0:
                results[listing.symbol] = count

    finally:
        session.close()

    logger.info(f"Incremental update: {sum(results.values())} new records")
    return results


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print("=== Bulk loading NIFTY 50 prices ===")
    from backend.app.data.ingestion.instrument_loader import SEED_SYMBOLS_NSE

    results = bulk_load_prices(SEED_SYMBOLS_NSE[:5], period="1y")
    for sym, count in results.items():
        print(f"  {sym}: {count} records")
