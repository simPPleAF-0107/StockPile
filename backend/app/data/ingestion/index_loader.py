"""
ArthNex AI — Market Index Data Loader

Fetches and stores NIFTY 50, SENSEX, and other index data.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Optional

import pandas as pd

from backend.app.database.session import SyncSessionFactory
from backend.app.database.models.market_data import MarketIndex

logger = logging.getLogger(__name__)

# Index definitions: name -> Yahoo Finance symbol
INDICES = {
    "NIFTY_50": "^NSEI",
    "SENSEX": "^BSESN",
    "NIFTY_BANK": "^NSEBANK",
    "NIFTY_IT": "^CNXIT",
    "NIFTY_MIDCAP_100": "NIFTY_MIDCAP_100.NS",
    "NIFTY_SMALLCAP_100": "NIFTY_SMLCAP_100.NS",
    "INDIA_VIX": "^INDIAVIX",
}


def fetch_index_data(
    yahoo_symbol: str,
    start: Optional[date] = None,
    end: Optional[date] = None,
    period: str = "2y",
) -> Optional[pd.DataFrame]:
    """Fetch index OHLCV from Yahoo Finance."""
    try:
        import yfinance as yf
    except ImportError:
        logger.error("yfinance not installed")
        return None

    try:
        t = yf.Ticker(yahoo_symbol)
        if start and end:
            df = t.history(start=start.isoformat(), end=end.isoformat())
        else:
            df = t.history(period=period)

        if df.empty:
            return None

        df = df.reset_index()
        df.columns = [c.lower().replace(" ", "_") for c in df.columns]

        return pd.DataFrame({
            "date": pd.to_datetime(df["date"]).dt.date,
            "open": df["open"].round(2),
            "high": df["high"].round(2),
            "low": df["low"].round(2),
            "close": df["close"].round(2),
            "volume": df.get("volume", pd.Series(0, index=df.index)).astype(int),
        })

    except Exception as e:
        logger.error(f"Failed to fetch index {yahoo_symbol}: {e}")
        return None


def load_index(
    index_name: str,
    period: str = "2y",
) -> int:
    """Load index data into the database.

    Returns number of records inserted.
    """
    if index_name not in INDICES:
        logger.error(f"Unknown index: {index_name}. Known: {list(INDICES.keys())}")
        return 0

    yahoo_sym = INDICES[index_name]
    df = fetch_index_data(yahoo_sym, period=period)

    if df is None or df.empty:
        return 0

    session = SyncSessionFactory()
    inserted = 0

    try:
        existing_dates = set(
            row[0]
            for row in session.query(MarketIndex.trade_date)
            .filter(MarketIndex.index_name == index_name)
            .all()
        )

        for _, row in df.iterrows():
            trade_date = row["date"]
            if trade_date in existing_dates:
                continue

            record = MarketIndex(
                index_name=index_name,
                trade_date=trade_date,
                open=row["open"],
                high=row["high"],
                low=row["low"],
                close=row["close"],
                volume=row["volume"],
                source="yahoo_finance",
            )
            session.add(record)
            inserted += 1

        if inserted > 0:
            session.commit()

    except Exception as e:
        session.rollback()
        logger.error(f"Failed to store index {index_name}: {e}")
    finally:
        session.close()

    logger.info(f"Index {index_name}: {inserted} records loaded")
    return inserted


def load_all_indices(period: str = "2y") -> dict[str, int]:
    """Load all defined market indices."""
    results = {}
    for name in INDICES:
        results[name] = load_index(name, period)
    return results


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print("=== Loading market indices ===")
    results = load_all_indices(period="1y")
    for name, count in results.items():
        print(f"  {name}: {count} records")
