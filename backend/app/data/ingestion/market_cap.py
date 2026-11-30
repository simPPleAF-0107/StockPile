"""
StockPile — Point-in-Time Historical Shares & Market Capitalization (Stage 1.2)

Stores exact Decimal `market_cap_inr` keyed by `(instrument_id, trading_date)`
with strict historical share-count provenance. Refuses to compute historical market
cap from today's shares outstanding unless explicitly replaced by historical snapshots.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import numpy as np
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from backend.app.data.ingestion.universe import resolve_provenance_flags
from backend.app.data.normalization.corporate_actions import assert_matching_provenance
from backend.app.database.models.instrument import Instrument
from backend.app.database.models.market_data import MarketCapHistory, MarketPrice

_INR_Q = Decimal("0.01")


def _coerce_date(raw: Any, field_name: str) -> date:
    if isinstance(raw, datetime):
        raise ValueError(f"'{field_name}' must be a calendar date, not datetime")
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return date.fromisoformat(raw.strip())
        except ValueError as exc:
            raise ValueError(f"invalid ISO date in '{field_name}': {raw!r}") from exc
    raise ValueError(f"missing or invalid '{field_name}': {raw!r}")


def _coerce_pos_int(raw: Any, field_name: str) -> int:
    if raw is None or isinstance(raw, bool | np.bool_):
        raise ValueError(f"invalid integer in '{field_name}': {raw!r}")
    if isinstance(raw, float) and not math.isfinite(raw):
        raise ValueError(f"non-finite value in '{field_name}': {raw!r}")
    try:
        dec = Decimal(str(raw).strip() if isinstance(raw, str) else str(raw))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"invalid integer in '{field_name}': {raw!r}") from exc
    if not dec.is_finite() or dec != dec.to_integral_value() or dec <= 0:
        raise ValueError(f"'{field_name}' must be a positive whole integer, got {raw!r}")
    return int(dec)


def _coerce_pos_decimal(raw: Any, field_name: str, *, quantum: Decimal | None = None) -> Decimal:
    if raw is None or isinstance(raw, bool | np.bool_):
        raise ValueError(f"invalid numeric in '{field_name}': {raw!r}")
    if isinstance(raw, float) and not math.isfinite(raw):
        raise ValueError(f"non-finite numeric in '{field_name}': {raw!r}")
    try:
        dec = Decimal(str(raw).strip() if isinstance(raw, str) else str(raw))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"invalid numeric in '{field_name}': {raw!r}") from exc
    if not dec.is_finite() or dec <= 0:
        raise ValueError(f"'{field_name}' must be strictly positive and finite, got {raw!r}")
    return dec.quantize(quantum, rounding=ROUND_HALF_UP) if quantum is not None else dec


def _coerce_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(UTC)
    if dt.tzinfo is None:
        raise ValueError("retrieved_at must be timezone-aware (UTC)")
    return dt.astimezone(UTC)


def compute_point_in_time_market_cap(
    close_price: Decimal | float | int | str,
    shares_outstanding: int | str,
) -> Decimal:
    """Compute exact INR market cap `close_price * shares_outstanding` rounded ROUND_HALF_UP."""
    px = _coerce_pos_decimal(close_price, "close_price")
    shares = _coerce_pos_int(shares_outstanding, "shares_outstanding")
    return (px * Decimal(shares)).quantize(_INR_Q, rounding=ROUND_HALF_UP)


def build_market_cap_records_as_of(
    price_rows: Sequence[dict[str, Any]],
    share_snapshots: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Align raw trading closes with strictly historical share-count snapshots (`effective_date <= trading_date`).

    Never peeks forward at share counts published after `trading_date`.
    """
    norm_shares: list[tuple[date, int]] = []
    for snap in share_snapshots:
        eff_raw = snap.get("effective_date") or snap.get("trading_date") or snap.get("period_end_date")
        eff_d = _coerce_date(eff_raw, "effective_date")
        sh = _coerce_pos_int(snap.get("shares_outstanding"), "shares_outstanding")
        norm_shares.append((eff_d, sh))
    norm_shares.sort(key=lambda x: x[0])

    if not norm_shares:
        raise ValueError("Cannot compute point-in-time market_cap without historical share_snapshots")

    records: list[dict[str, Any]] = []
    for row in sorted(price_rows, key=lambda r: _coerce_date(r.get("trading_date") or r.get("date"), "trading_date")):
        td = _coerce_date(row.get("trading_date") or row.get("date"), "trading_date")
        close_p = _coerce_pos_decimal(row.get("close"), "close")
        eligible = [s for s in norm_shares if s[0] <= td]
        if not eligible:
            raise ValueError(
                f"No point-in-time shares_outstanding available on or before {td.isoformat()}; "
                "refusing forward share backfill"
            )
        shares_val = eligible[-1][1]
        records.append(
            {
                "trading_date": td,
                "shares_outstanding": shares_val,
                "market_cap_inr": compute_point_in_time_market_cap(close_p, shares_val),
            }
        )
    return records


def ingest_market_cap_history(
    session: Session,
    instrument_id: int,
    records: Sequence[dict[str, Any]],
    *,
    source: str = "local_csv_unverified",
    retrieved_at: datetime | None = None,
    is_official_feed: bool = False,
    is_synthetic: bool = False,
    provenance_tier: str | None = None,
    derive_from_db_close: bool = False,
) -> dict[str, int]:
    """Validate and store point-in-time `market_cap_history` rows cleanly in exact Decimal."""
    clean_source = source.strip()
    if not clean_source:
        raise ValueError("source must be non-empty")
    if session.get(Instrument, instrument_id) is None:
        raise ValueError(f"Unknown instrument_id={instrument_id}")

    ret_at = _coerce_utc(retrieved_at)
    tier, official_flag, synth_flag = resolve_provenance_flags(
        is_synthetic=is_synthetic,
        is_official_feed=is_official_feed,
        provenance_tier=provenance_tier,
    )

    inserted = 0
    skipped = 0
    seen_dates: set[date] = set()

    for idx, raw in enumerate(records, start=1):
        td = _coerce_date(raw.get("trading_date") or raw.get("date"), "trading_date")
        if td in seen_dates:
            raise ValueError(f"Row {idx}: duplicate trading_date={td} in market_cap_history batch")
        seen_dates.add(td)

        shares = _coerce_pos_int(raw.get("shares_outstanding"), "shares_outstanding")

        mcap_raw = raw.get("market_cap_inr")
        close_raw = raw.get("close_price") if raw.get("close_price") is not None else raw.get("close")

        if mcap_raw is not None:
            mcap_dec = _coerce_pos_decimal(mcap_raw, "market_cap_inr", quantum=_INR_Q)
        elif close_raw is not None:
            mcap_dec = compute_point_in_time_market_cap(close_raw, shares)
        elif derive_from_db_close:
            px = session.execute(
                select(MarketPrice).where(
                    MarketPrice.instrument_id == instrument_id,
                    MarketPrice.trading_date == td,
                )
            ).scalar_one_or_none()
            if px is None:
                raise ValueError(
                    f"Row {idx}: missing market_cap_inr and no MarketPrice on trading_date={td}"
                )
            mcap_dec = compute_point_in_time_market_cap(px.close, shares)
        else:
            raise ValueError(
                f"Row {idx}: market_cap_inr or same-date close_price required for trading_date={td}"
            )

        existing = session.execute(
            select(MarketCapHistory).where(
                MarketCapHistory.instrument_id == instrument_id,
                MarketCapHistory.trading_date == td,
            )
        ).scalar_one_or_none()
        if existing is not None:
            if existing.shares_outstanding == shares and existing.market_cap_inr == mcap_dec:
                assert_matching_provenance(
                    existing,
                    dataset_label="market_cap_history",
                    identity_desc=f"instrument_id={instrument_id}, trading_date={td}",
                    provenance_tier=tier,
                    is_official_feed=official_flag,
                    is_synthetic=synth_flag,
                )
                skipped += 1
                continue
            raise ValueError(
                f"Conflicting market_cap_history already stored for instrument_id={instrument_id} "
                f"on trading_date={td}"
            )

        session.add(
            MarketCapHistory(
                instrument_id=instrument_id,
                trading_date=td,
                shares_outstanding=shares,
                market_cap_inr=mcap_dec,
                source=clean_source,
                provenance_tier=tier,
                is_official_feed=official_flag,
                is_synthetic=synth_flag,
                retrieved_at=ret_at,
            )
        )
        inserted += 1

    session.flush()
    return {"inserted": inserted, "skipped": skipped}


def get_market_cap_as_of(
    session: Session,
    instrument_id: int,
    as_of_date: date,
    *,
    include_synthetic: bool = False,
) -> MarketCapHistory | None:
    """Retrieve latest point-in-time `MarketCapHistory` on or before `as_of_date`."""
    filters = [
        MarketCapHistory.instrument_id == instrument_id,
        MarketCapHistory.trading_date <= as_of_date,
    ]
    if not include_synthetic:
        filters.append(MarketCapHistory.is_synthetic.is_(False))
    stmt = (
        select(MarketCapHistory)
        .where(and_(*filters))
        .order_by(MarketCapHistory.trading_date.desc())
        .limit(1)
    )
    return session.execute(stmt).scalar_one_or_none()
