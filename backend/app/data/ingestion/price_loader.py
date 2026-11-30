"""
StockPile — Price Data Loader

Fetches historical OHLCV data from Yahoo Finance and stores it in the database.
Supports initial bulk loading and incremental daily updates.
"""
from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from backend.app.data.ingestion.universe import (
    assert_matching_row_provenance,
    resolve_provenance_flags,
)
from backend.app.data.validation.validators import OHLCVValidator
from backend.app.database.models.instrument import Exchange, ExchangeListing
from backend.app.database.models.market_data import DailyReturn, MarketPrice
from backend.app.database.session import SyncSessionFactory

logger = logging.getLogger(__name__)
_PX_QUANT = Decimal("0.0001")
_TWO_QUANT = Decimal("0.01")
_RET_QUANT = Decimal("0.000001")


def _to_decimal(val: Any, quantum: Decimal) -> Decimal:
    dec = val if isinstance(val, Decimal) else Decimal(str(val))
    return dec.quantize(quantum, rounding=ROUND_HALF_UP)


def _optional_decimal(row: Any, key: str, quantum: Decimal) -> Decimal | None:
    if key not in row or pd.isna(row[key]):
        return None
    return _to_decimal(row[key], quantum)


def yahoo_symbol(symbol: str, exchange: Exchange) -> str:
    """Convert to Yahoo Finance ticker format."""
    suffix = ".NS" if exchange == Exchange.NSE else ".BO"
    return f"{symbol}{suffix}"


def _ensure_utc_datetime(retrieved_at: datetime | None) -> datetime:
    """Validate or default a provenance timestamp in UTC."""
    if retrieved_at is None:
        return datetime.now(UTC)
    if retrieved_at.tzinfo is None:
        raise ValueError("retrieved_at must be timezone-aware (UTC)")
    return retrieved_at.astimezone(UTC)


def fetch_ohlcv(
    symbol: str,
    exchange: Exchange,
    start: date | None = None,
    end: date | None = None,
    period: str = "2y",
) -> pd.DataFrame | None:
    """Fetch OHLCV data from Yahoo Finance.

    Returns DataFrame with columns: date, open, high, low, close, volume, adj_close
    Preserves adjusted close as None when absent rather than copying unadjusted close.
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

        adj_col = "adj_close" if "adj_close" in df.columns else None
        result = pd.DataFrame({
            "date": pd.to_datetime(df["date"]).dt.date,
            "open": pd.to_numeric(df["open"], errors="coerce").round(4),
            "high": pd.to_numeric(df["high"], errors="coerce").round(4),
            "low": pd.to_numeric(df["low"], errors="coerce").round(4),
            "close": pd.to_numeric(df["close"], errors="coerce").round(4),
            "volume": pd.to_numeric(df["volume"], errors="coerce"),
            "adj_close": (
                pd.to_numeric(df[adj_col], errors="coerce").round(4)
                if adj_col is not None
                else pd.Series([None] * len(df), dtype=object)
            ),
        })

        validation = OHLCVValidator().validate(result)
        if not validation.valid:
            logger.warning(f"OHLCV validation issues for {ticker}: {validation.errors}")
            return None

        return result

    except Exception as e:
        logger.error(f"Failed to fetch {ticker}: {e}")
        return None


def ingest_ohlcv(
    session: Session,
    instrument_id: int,
    df: pd.DataFrame,
    *,
    source: str,
    retrieved_at: datetime | None = None,
    validate: bool = True,
    is_synthetic: bool = False,
    is_official_feed: bool = False,
    provenance_tier: str | None = None,
) -> dict[str, Any]:
    """Validate and idempotently ingest raw unadjusted OHLCV rows + DailyReturn series.

    Raises ValueError if source provenance is missing, conflicts on duplicate dates,
    or OHLCV validation fails.
    Preserves adjusted_close=None when unavailable instead of copying close, and stores
    exact Decimal values cleanly for prices and optional market-microstructure metadata.
    """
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
        validation = OHLCVValidator().validate(df)
        if not validation.valid:
            raise ValueError(f"OHLCV validation failed: {'; '.join(validation.errors)}")
    elif df.empty:
        raise ValueError("OHLCV DataFrame is empty")

    existing_by_date: dict[date, MarketPrice] = {
        row.trading_date: row
        for row in session.query(MarketPrice)
        .filter(MarketPrice.instrument_id == instrument_id)
        .all()
    }

    adj_col: str | None = None
    if "adjusted_close" in df.columns:
        adj_col = "adjusted_close"
    elif "adj_close" in df.columns:
        adj_col = "adj_close"

    inserted = 0
    skipped = 0
    has_suspended = "is_suspended" in df.columns
    has_synth_col = "is_synthetic" in df.columns

    for _, row in df.iterrows():
        raw_date = pd.to_datetime(row["date"]).date()
        row_synth = bool(resolved_synth) or (
            bool(row["is_synthetic"]) if has_synth_col and pd.notna(row["is_synthetic"]) else False
        )
        if row_synth and resolved_official:
            raise ValueError("Synthetic OHLCV rows cannot declare is_official_feed=True")
        if raw_date in existing_by_date:
            assert_matching_row_provenance(
                existing_by_date[raw_date],
                dataset_label="market_prices",
                identity_desc=f"instrument_id={instrument_id}, trading_date={raw_date}",
                source=clean_source,
                provenance_tier=resolved_tier if provenance_tier is not None else None,
                is_official_feed=resolved_official if is_official_feed else None,
                is_synthetic=row_synth,
            )
            skipped += 1
            continue

        adj_val: Decimal | None = _optional_decimal(row, adj_col, _PX_QUANT) if adj_col is not None else None
        susp_val = bool(row["is_suspended"]) if has_suspended and pd.notna(row["is_suspended"]) else False

        price = MarketPrice(
            instrument_id=instrument_id,
            trading_date=raw_date,
            open=_to_decimal(row["open"], _PX_QUANT),
            high=_to_decimal(row["high"], _PX_QUANT),
            low=_to_decimal(row["low"], _PX_QUANT),
            close=_to_decimal(row["close"], _PX_QUANT),
            volume=int(row["volume"]),
            adjusted_close=adj_val,
            turnover_inr=_optional_decimal(row, "turnover_inr", _TWO_QUANT),
            deliverable_pct=_optional_decimal(row, "deliverable_pct", _TWO_QUANT),
            upper_circuit=_optional_decimal(row, "upper_circuit", _PX_QUANT),
            lower_circuit=_optional_decimal(row, "lower_circuit", _PX_QUANT),
            is_suspended=susp_val,
            is_synthetic=row_synth,
            source=clean_source,
            retrieved_at=ts,
        )
        session.add(price)
        existing_by_date[raw_date] = price
        inserted += 1

    if inserted > 0:
        session.flush()
    returns_count = compute_daily_returns(session, instrument_id)

    return {
        "inserted": inserted,
        "skipped": skipped,
        "daily_returns_written": returns_count,
    }


def compute_daily_returns(session: Session, instrument_id: int) -> int:
    """Compute and store 1d/5d/20d/60d forward-safe trailing returns idempotently."""
    prices = (
        session.query(MarketPrice)
        .filter(MarketPrice.instrument_id == instrument_id)
        .order_by(MarketPrice.trading_date.asc())
        .all()
    )

    if len(prices) < 2:
        return 0

    session.query(DailyReturn).filter(
        DailyReturn.instrument_id == instrument_id
    ).delete(synchronize_session=False)
    session.flush()

    closes = [Decimal(str(p.close)) for p in prices]
    dates = [p.trading_date for p in prices]

    def _window_return(idx: int, lookback: int) -> Decimal | None:
        if idx < lookback:
            return None
        prev_close = closes[idx - lookback]
        curr_close = closes[idx]
        if prev_close <= 0:
            return None
        return ((curr_close - prev_close) / prev_close).quantize(_RET_QUANT, rounding=ROUND_HALF_UP)

    written = 0
    for i in range(1, len(prices)):
        ret = DailyReturn(
            instrument_id=instrument_id,
            date=dates[i],
            return_1d=_window_return(i, 1),
            return_5d=_window_return(i, 5),
            return_20d=_window_return(i, 20),
            return_60d=_window_return(i, 60),
        )
        session.add(ret)
        written += 1

    session.flush()
    return written


def _compute_daily_returns(session: Session, instrument_id: int) -> int:
    """Backward-compatible wrapper for compute_daily_returns."""
    return compute_daily_returns(session, instrument_id)


def load_prices_for_instrument(
    instrument_id: int,
    symbol: str,
    exchange: Exchange,
    start: date | None = None,
    end: date | None = None,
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
        res = ingest_ohlcv(
            session,
            instrument_id,
            df,
            source="yahoo_finance",
            retrieved_at=datetime.now(UTC),
        )
        session.commit()
        inserted = res["inserted"]
        if inserted > 0:
            logger.info(f"{symbol}: Inserted {inserted} price records")

    except Exception as e:
        session.rollback()
        logger.error(f"Failed to store prices for {symbol}: {e}")
    finally:
        session.close()

    return inserted


def bulk_load_prices(
    symbols: list[str] | None = None,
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
                session.query(func.max(MarketPrice.trading_date))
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
