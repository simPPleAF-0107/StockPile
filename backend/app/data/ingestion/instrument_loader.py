"""
ArthNex AI — Instrument Loader

Loads listed instruments from NSE/BSE bhav-copy CSVs or Yahoo Finance
into the instruments table.
"""
from __future__ import annotations

import csv
import logging
from io import StringIO
from pathlib import Path
from typing import Optional

import httpx

from backend.app.config import settings
from backend.app.database.session import SyncSessionFactory
from backend.app.database.models.instrument import (
    Exchange,
    ExchangeListing,
    Instrument,
    MarketCapCategory,
)

logger = logging.getLogger(__name__)

# NSE equity list URL (CSV download)
NSE_EQUITY_LIST_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"

# BSE equity list URL
BSE_EQUITY_LIST_URL = "https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w"

# Curated NIFTY 50 + NIFTY NEXT 50 symbols for initial seeding
SEED_SYMBOLS_NSE = [
    "RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK",
    "HINDUNILVR", "ITC", "SBIN", "BHARTIARTL", "KOTAKBANK",
    "LT", "AXISBANK", "BAJFINANCE", "MARUTI", "TITAN",
    "SUNPHARMA", "ASIANPAINT", "HCLTECH", "WIPRO", "ULTRACEMCO",
    "NESTLEIND", "TATAMOTORS", "NTPC", "POWERGRID", "M&M",
    "JSWSTEEL", "TATASTEEL", "ADANIENT", "ADANIPORTS", "ONGC",
    "COALINDIA", "BAJAJFINSV", "TECHM", "DRREDDY", "INDUSINDBK",
    "DIVISLAB", "CIPLA", "HEROMOTOCO", "EICHERMOT", "APOLLOHOSP",
    "BPCL", "GRASIM", "BRITANNIA", "TATACONSUM", "HINDALCO",
    "BAJAJ-AUTO", "SBILIFE", "HDFCLIFE", "UPL", "SHRIRAMFIN",
]


def classify_market_cap(mcap_cr: Optional[float]) -> MarketCapCategory:
    """Classify market cap in crores into Large/Mid/Small/Micro."""
    if mcap_cr is None:
        return MarketCapCategory.SMALL_CAP
    if mcap_cr >= 20_000:
        return MarketCapCategory.LARGE_CAP
    if mcap_cr >= 5_000:
        return MarketCapCategory.MID_CAP
    if mcap_cr >= 1_000:
        return MarketCapCategory.SMALL_CAP
    return MarketCapCategory.MICRO_CAP


def seed_nifty_instruments() -> int:
    """Seed the database with NIFTY 50 + Next 50 instruments.

    Uses Yahoo Finance metadata to populate company names, sectors, ISINs.
    Returns the number of instruments created.
    """
    try:
        import yfinance as yf
    except ImportError:
        logger.error("yfinance not installed. Run: pip install yfinance")
        return 0

    created = 0
    session = SyncSessionFactory()

    try:
        for symbol in SEED_SYMBOLS_NSE:
            yahoo_symbol = f"{symbol}.NS"

            # Check if already exists
            existing = (
                session.query(Instrument)
                .join(ExchangeListing)
                .filter(ExchangeListing.symbol == symbol)
                .first()
            )
            if existing:
                logger.debug(f"Instrument {symbol} already exists, skipping")
                continue

            try:
                ticker = yf.Ticker(yahoo_symbol)
                info = ticker.info or {}

                isin = info.get("isin", f"INE-{symbol}")
                company_name = info.get("longName") or info.get("shortName") or symbol
                sector = info.get("sector", "Unknown")
                industry = info.get("industry", "Unknown")
                mcap = info.get("marketCap")
                mcap_cr = mcap / 1e7 if mcap else None

                instrument = Instrument(
                    isin=isin,
                    company_name=company_name,
                    sector=sector,
                    industry=industry,
                    market_cap_category=classify_market_cap(mcap_cr),
                    active=True,
                )
                session.add(instrument)
                session.flush()

                listing = ExchangeListing(
                    instrument_id=instrument.id,
                    exchange=Exchange.NSE,
                    symbol=symbol,
                    series="EQ",
                )
                session.add(listing)
                session.commit()

                created += 1
                logger.info(f"Created instrument: {symbol} ({company_name})")

            except Exception as e:
                session.rollback()
                logger.warning(f"Failed to load {symbol}: {e}")
                continue

    finally:
        session.close()

    logger.info(f"Instrument seeding complete: {created} new instruments")
    return created


def load_nse_equity_list() -> int:
    """Load full NSE equity list from EQUITY_L.csv bhavcopy.

    Returns number of instruments loaded.
    """
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Accept": "text/csv",
        "Referer": "https://www.nseindia.com/",
    }

    created = 0
    session = SyncSessionFactory()

    try:
        with httpx.Client(timeout=30, follow_redirects=True) as client:
            resp = client.get(NSE_EQUITY_LIST_URL, headers=headers)
            resp.raise_for_status()

        reader = csv.DictReader(StringIO(resp.text))
        for row in reader:
            symbol = row.get("SYMBOL", "").strip()
            isin = row.get(" ISIN NUMBER", row.get("ISIN NUMBER", "")).strip()
            name = row.get("NAME OF COMPANY", "").strip()
            series = row.get(" SERIES", row.get("SERIES", "EQ")).strip()

            if not symbol or series != "EQ":
                continue

            existing = (
                session.query(ExchangeListing)
                .filter_by(exchange=Exchange.NSE, symbol=symbol)
                .first()
            )
            if existing:
                continue

            # Check if ISIN exists
            instrument = (
                session.query(Instrument).filter_by(isin=isin).first()
                if isin
                else None
            )
            if not instrument:
                instrument = Instrument(
                    isin=isin or f"NSE-{symbol}",
                    company_name=name or symbol,
                    active=True,
                )
                session.add(instrument)
                session.flush()

            listing = ExchangeListing(
                instrument_id=instrument.id,
                exchange=Exchange.NSE,
                symbol=symbol,
                series=series,
            )
            session.add(listing)
            created += 1

            if created % 100 == 0:
                session.commit()
                logger.info(f"Loaded {created} NSE instruments so far...")

        session.commit()

    except httpx.HTTPError as e:
        logger.error(f"Failed to fetch NSE equity list: {e}")
        session.rollback()
    finally:
        session.close()

    logger.info(f"NSE equity list loaded: {created} new listings")
    return created


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print("=== Seeding NIFTY instruments ===")
    n = seed_nifty_instruments()
    print(f"Created {n} instruments")
