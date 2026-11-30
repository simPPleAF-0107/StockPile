"""
StockPile — Market Index Data Loader

Fetches and stores NIFTY 50, SENSEX, and other index data.
"""
from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from backend.app.data.ingestion.universe import (
    assert_matching_row_provenance,
    resolve_provenance_flags,
)
from backend.app.data.validation.validators import OHLCVValidator
from backend.app.database.models.market_data import MarketIndex
from backend.app.database.session import SyncSessionFactory

logger = logging.getLogger(__name__)
_PX_QUANT = Decimal("0.0001")


def _to_decimal(val: Any) -> Decimal:
    dec = val if isinstance(val, Decimal) else Decimal(str(val))
    return dec.quantize(_PX_QUANT, rounding=ROUND_HALF_UP)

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


def _ensure_utc_datetime(retrieved_at: datetime | None) -> datetime:
    """Validate or default a provenance timestamp in UTC."""
    if retrieved_at is None:
        return datetime.now(UTC)
    if retrieved_at.tzinfo is None:
        raise ValueError("retrieved_at must be timezone-aware (UTC)")
    return retrieved_at.astimezone(UTC)


def fetch_index_data(
    yahoo_symbol: str,
    start: date | None = None,
    end: date | None = None,
    period: str = "2y",
) -> pd.DataFrame | None:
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

        vol_series = (
            pd.to_numeric(df["volume"], errors="coerce")
            if "volume" in df.columns
            else pd.Series([None] * len(df), dtype=object)
        )
        result = pd.DataFrame({
            "date": pd.to_datetime(df["date"]).dt.date,
            "open": pd.to_numeric(df["open"], errors="coerce").round(4),
            "high": pd.to_numeric(df["high"], errors="coerce").round(4),
            "low": pd.to_numeric(df["low"], errors="coerce").round(4),
            "close": pd.to_numeric(df["close"], errors="coerce").round(4),
            "volume": vol_series,
        })

        validation = OHLCVValidator().validate(result, require_volume=False)
        if not validation.valid:
            logger.warning(f"Index validation failed for {yahoo_symbol}: {validation.errors}")
            return None

        return result

    except Exception as e:
        logger.error(f"Failed to fetch index {yahoo_symbol}: {e}")
        return None


def ingest_index_ohlcv(
    session: Session,
    index_name: str,
    df: pd.DataFrame,
    *,
    source: str,
    retrieved_at: datetime | None = None,
    validate: bool = True,
    is_synthetic: bool = False,
    is_official_feed: bool = False,
    provenance_tier: str | None = None,
) -> dict[str, Any]:
    """Validate and idempotently ingest index OHLCV rows in caller transaction."""
    clean_name = index_name.strip() if isinstance(index_name, str) else ""
    if not clean_name:
        raise ValueError("index_name must be a non-empty string")
    clean_source = source.strip() if isinstance(source, str) else ""
    if not clean_source:
        raise ValueError("source provenance must be a non-empty string")
    ts = _ensure_utc_datetime(retrieved_at)
    resolved_tier, resolved_official, resolved_synth = resolve_provenance_flags(
        is_synthetic=is_synthetic,
        is_official_feed=is_official_feed,
        provenance_tier=provenance_tier,
    )

    if validate:
        validation = OHLCVValidator().validate(df, require_volume=False)
        if not validation.valid:
            raise ValueError(f"Index OHLCV validation failed: {'; '.join(validation.errors)}")
    elif df.empty:
        raise ValueError("Index OHLCV DataFrame is empty")

    existing_by_date: dict[date, MarketIndex] = {
        row.date: row
        for row in session.query(MarketIndex)
        .filter(MarketIndex.name == clean_name)
        .all()
    }

    inserted = 0
    skipped = 0
    has_volume = "volume" in df.columns
    has_synth_col = "is_synthetic" in df.columns

    for _, row in df.iterrows():
        trade_date = pd.to_datetime(row["date"]).date()
        row_synth = bool(resolved_synth) or (
            bool(row["is_synthetic"]) if has_synth_col and pd.notna(row["is_synthetic"]) else False
        )
        if row_synth and resolved_official:
            raise ValueError("Synthetic index OHLCV rows cannot declare is_official_feed=True")
        if trade_date in existing_by_date:
            assert_matching_row_provenance(
                existing_by_date[trade_date],
                dataset_label="market_indices",
                identity_desc=f"index={clean_name}, date={trade_date}",
                source=clean_source,
                provenance_tier=resolved_tier if provenance_tier is not None else None,
                is_official_feed=resolved_official if is_official_feed else None,
                is_synthetic=row_synth,
            )
            skipped += 1
            continue

        vol_val: int | None = None
        if has_volume and pd.notna(row["volume"]):
            vol_val = int(row["volume"])

        record = MarketIndex(
            name=clean_name,
            date=trade_date,
            open=_to_decimal(row["open"]),
            high=_to_decimal(row["high"]),
            low=_to_decimal(row["low"]),
            close=_to_decimal(row["close"]),
            volume=vol_val,
            is_synthetic=row_synth,
            source=clean_source,
            retrieved_at=ts,
        )
        session.add(record)
        existing_by_date[trade_date] = record
        inserted += 1

    if inserted > 0:
        session.flush()

    return {"inserted": inserted, "skipped": skipped}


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
        res = ingest_index_ohlcv(
            session,
            index_name,
            df,
            source="yahoo_finance",
            retrieved_at=datetime.now(UTC),
        )
        session.commit()
        inserted = res["inserted"]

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
