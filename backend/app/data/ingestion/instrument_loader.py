"""
StockPile — Instrument Loader

Loads listed instruments from NSE/BSE bhav-copy CSVs or Yahoo Finance
into the instruments table.
"""
from __future__ import annotations

import csv
import logging
import re
from collections.abc import Sequence
from datetime import date
from io import StringIO
from typing import Any

import httpx
from sqlalchemy.orm import Session

from backend.app.database.models.instrument import (
    Exchange,
    ExchangeListing,
    Instrument,
    ListingStatus,
    MarketCapCategory,
)
from backend.app.database.session import SyncSessionFactory

logger = logging.getLogger(__name__)

# NSE equity list URL (CSV download)
NSE_EQUITY_LIST_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"

# BSE equity list URL
BSE_EQUITY_LIST_URL = "https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w"

# Standard ISO 6166 12-character ISIN pattern (2-letter country + 9 alnum + 1 numeric check digit)
ISIN_PATTERN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")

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


def normalize_isin(isin: str | None) -> str | None:
    """Normalize and validate an ISIN string; return None if missing or malformed."""
    if isin is None:
        return None
    cleaned = str(isin).strip().upper()
    if not cleaned or not ISIN_PATTERN.fullmatch(cleaned):
        return None
    return cleaned


def is_valid_isin(isin: str | None) -> bool:
    """Return True iff the provided ISIN satisfies the 12-character ISO 6166 format."""
    return normalize_isin(isin) is not None


def classify_market_cap(mcap_cr: float | None) -> MarketCapCategory | None:
    """Classify market cap in crores into Large/Mid/Small/Micro, or None if unavailable."""
    if mcap_cr is None or mcap_cr <= 0:
        return None
    if mcap_cr >= 20_000:
        return MarketCapCategory.LARGE
    if mcap_cr >= 5_000:
        return MarketCapCategory.MID
    if mcap_cr >= 1_000:
        return MarketCapCategory.SMALL
    return MarketCapCategory.MICRO


def parse_nse_equity_csv(csv_text: str) -> list[dict[str, Any]]:
    """Parse NSE EQUITY_L CSV content into normalized instrument-listing records."""
    records: list[dict[str, Any]] = []
    reader = csv.DictReader(StringIO(csv_text))
    for row in reader:
        normalized_row = {
            str(k).strip().upper(): (v.strip() if isinstance(v, str) else "")
            for k, v in row.items()
            if k is not None
        }
        symbol = normalized_row.get("SYMBOL", "")
        isin = normalized_row.get("ISIN NUMBER", normalized_row.get("ISIN", ""))
        company_name = normalized_row.get("NAME OF COMPANY", "")
        series = normalized_row.get("SERIES", "")
        records.append(
            {
                "symbol": symbol,
                "exchange": Exchange.NSE,
                "isin": isin,
                "company_name": company_name,
                "segment": series or None,
            }
        )
    return records


def ingest_instruments(
    session: Session,
    records: Sequence[dict[str, Any]],
    *,
    fail_on_error: bool = False,
) -> dict[str, Any]:
    """Deterministically ingest instrument and exchange listing records into an active session.

    Preserves valid 12-char ISINs, rejects missing/malformed ISINs without fabricating
    identifiers, preserves exchange series in ``ExchangeListing.segment``, and operates
    idempotently without committing (caller owns transaction commit/rollback).
    """
    summary: dict[str, Any] = {
        "created_instruments": 0,
        "created_listings": 0,
        "skipped": 0,
        "rejected": [],
    }

    for idx, raw in enumerate(records):
        symbol = str(raw.get("symbol") or "").strip().upper()
        if not symbol:
            msg = f"Row {idx}: missing exchange symbol"
            if fail_on_error:
                raise ValueError(msg)
            summary["rejected"].append(msg)
            continue

        isin = normalize_isin(raw.get("isin"))
        if isin is None:
            msg = f"Row {idx} ({symbol}): invalid or missing ISIN {raw.get('isin')!r}"
            if fail_on_error:
                raise ValueError(msg)
            logger.warning(msg)
            summary["rejected"].append(msg)
            continue

        raw_exchange = raw.get("exchange", Exchange.NSE)
        try:
            exchange = (
                raw_exchange
                if isinstance(raw_exchange, Exchange)
                else Exchange(str(raw_exchange).strip().upper())
            )
        except ValueError as exc:
            msg = f"Row {idx} ({symbol}): invalid exchange {raw_exchange!r}"
            if fail_on_error:
                raise ValueError(msg) from exc
            summary["rejected"].append(msg)
            continue

        company_name = str(raw.get("company_name") or "").strip() or symbol
        sector = raw.get("sector")
        industry = raw.get("industry")
        segment_raw = raw.get("segment") if raw.get("segment") is not None else raw.get("series")
        segment = str(segment_raw).strip().upper() if segment_raw and str(segment_raw).strip() else None
        exchange_token = (
            str(raw["exchange_token"]).strip()
            if raw.get("exchange_token") is not None and str(raw["exchange_token"]).strip()
            else None
        )

        mcap_category = raw.get("market_cap_category")
        if mcap_category is None and raw.get("mcap_cr") is not None:
            mcap_category = classify_market_cap(float(raw["mcap_cr"]))
        elif isinstance(mcap_category, str):
            mcap_category = MarketCapCategory(mcap_category.strip().upper())

        raw_status = raw.get("listing_status", ListingStatus.ACTIVE)
        try:
            listing_status = (
                raw_status
                if isinstance(raw_status, ListingStatus)
                else ListingStatus(str(raw_status).strip().upper())
            )
        except ValueError as exc:
            msg = f"Row {idx} ({symbol}): invalid listing_status {raw_status!r}"
            if fail_on_error:
                raise ValueError(msg) from exc
            summary["rejected"].append(msg)
            continue

        listed_date_val = raw.get("listed_date")
        delisted_date_val = raw.get("delisted_date")
        if (
            isinstance(listed_date_val, date)
            and isinstance(delisted_date_val, date)
            and delisted_date_val < listed_date_val
        ):
            msg = f"Row {idx} ({symbol}): delisted_date {delisted_date_val} precedes listed_date {listed_date_val}"
            if fail_on_error:
                raise ValueError(msg)
            summary["rejected"].append(msg)
            continue
        is_synth_val = bool(raw.get("is_synthetic", False))

        existing_listing = (
            session.query(ExchangeListing)
            .filter_by(exchange=exchange, symbol=symbol)
            .first()
        )
        if existing_listing is not None:
            existing_inst = session.get(Instrument, existing_listing.instrument_id)
            if existing_inst is not None and existing_inst.isin != isin:
                msg = (
                    f"Row {idx} ({exchange.value}:{symbol}): symbol conflict — "
                    f"existing ISIN {existing_inst.isin} != incoming {isin}"
                )
                if fail_on_error:
                    raise ValueError(msg)
                summary["rejected"].append(msg)
                continue

            # Idempotent update of optional metadata if changed
            if segment is not None and existing_listing.segment != segment:
                existing_listing.segment = segment
            if existing_inst is not None:
                if raw.get("company_name") and existing_inst.company_name != company_name:
                    existing_inst.company_name = company_name
                if sector is not None:
                    existing_inst.sector = sector
                if industry is not None:
                    existing_inst.industry = industry
                if mcap_category is not None:
                    existing_inst.market_cap_category = mcap_category
                if "listing_status" in raw:
                    existing_inst.listing_status = listing_status
                if "listed_date" in raw:
                    existing_inst.listed_date = listed_date_val
                if "delisted_date" in raw:
                    existing_inst.delisted_date = delisted_date_val
                if "active" in raw:
                    existing_inst.active = bool(raw["active"])
                if "is_synthetic" in raw:
                    existing_inst.is_synthetic = existing_inst.is_synthetic or is_synth_val
            summary["skipped"] += 1
            continue

        instrument = session.query(Instrument).filter_by(isin=isin).first()
        if instrument is None:
            default_active = listing_status in {ListingStatus.ACTIVE, ListingStatus.SUSPENDED}
            instrument = Instrument(
                isin=isin,
                company_name=company_name,
                sector=sector,
                industry=industry,
                market_cap_category=mcap_category,
                active=bool(raw.get("active", default_active)),
                listing_status=listing_status,
                listed_date=listed_date_val,
                delisted_date=delisted_date_val,
                is_synthetic=is_synth_val,
            )
            session.add(instrument)
            session.flush()
            summary["created_instruments"] += 1
        else:
            existing_pair = (
                session.query(ExchangeListing)
                .filter_by(instrument_id=instrument.id, exchange=exchange)
                .first()
            )
            if existing_pair is not None:
                msg = (
                    f"Row {idx} ({exchange.value}:{symbol}): instrument {isin} already "
                    f"listed on {exchange.value} as {existing_pair.symbol}"
                )
                if fail_on_error:
                    raise ValueError(msg)
                summary["rejected"].append(msg)
                continue

        is_primary_default = exchange == Exchange.NSE and not (
            session.query(ExchangeListing)
            .filter_by(instrument_id=instrument.id, is_primary=True)
            .first()
        )
        listing = ExchangeListing(
            instrument_id=instrument.id,
            exchange=exchange,
            symbol=symbol,
            exchange_token=exchange_token,
            segment=segment,
            is_primary=bool(raw.get("is_primary", is_primary_default)),
        )
        session.add(listing)
        session.flush()
        summary["created_listings"] += 1

    return summary


def seed_nifty_instruments() -> int:
    """Seed the database with NIFTY 50 + Next 50 instruments.

    Uses Yahoo Finance metadata to populate company names, sectors, and valid ISINs.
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

            existing = (
                session.query(ExchangeListing)
                .filter_by(exchange=Exchange.NSE, symbol=symbol)
                .first()
            )
            if existing:
                logger.debug(f"Instrument {symbol} already exists, skipping")
                continue

            try:
                ticker = yf.Ticker(yahoo_symbol)
                info = ticker.info or {}

                isin = normalize_isin(info.get("isin"))
                if isin is None:
                    logger.warning(f"Skipping {symbol}: missing or invalid ISIN from provider")
                    continue

                mcap = info.get("marketCap")
                mcap_cr = mcap / 1e7 if mcap else None

                res = ingest_instruments(
                    session,
                    [
                        {
                            "symbol": symbol,
                            "exchange": Exchange.NSE,
                            "isin": isin,
                            "company_name": info.get("longName") or info.get("shortName") or symbol,
                            "sector": info.get("sector"),
                            "industry": info.get("industry"),
                            "mcap_cr": mcap_cr,
                            "segment": "EQ",
                        }
                    ],
                )
                session.commit()
                created += res["created_instruments"]
                if res["created_instruments"]:
                    logger.info(f"Created instrument: {symbol} ({isin})")

            except Exception as e:
                session.rollback()
                logger.warning(f"Failed to load {symbol}: {e}")
                continue

    finally:
        session.close()

    logger.info(f"Instrument seeding complete: {created} new instruments")
    return created


def load_nse_equity_list(csv_text: str | None = None) -> int:
    """Load full NSE equity list from EQUITY_L.csv bhavcopy or provided CSV text.

    Returns number of exchange listings created.
    """
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Accept": "text/csv",
        "Referer": "https://www.nseindia.com/",
    }

    session = SyncSessionFactory()
    created = 0

    try:
        if csv_text is None:
            with httpx.Client(timeout=30, follow_redirects=True) as client:
                resp = client.get(NSE_EQUITY_LIST_URL, headers=headers)
                resp.raise_for_status()
            csv_text = resp.text

        records = parse_nse_equity_csv(csv_text)
        summary = ingest_instruments(session, records)
        session.commit()
        created = summary["created_listings"]

    except httpx.HTTPError as e:
        logger.error(f"Failed to fetch NSE equity list: {e}")
        session.rollback()
    except Exception as e:
        logger.error(f"Failed to load NSE equity list: {e}")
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
