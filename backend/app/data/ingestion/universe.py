"""
StockPile — Survivorship-Aware Universe Eligibility & Index Membership (Stage 1.1)

Interval Conventions:
- Instrument lifecycle `[listed_date, delisted_date]` (inclusive endpoints):
  an instrument listed on D is eligible on D; an instrument delisted on D remains
  eligible through D and is excluded for dates > D.
- Index membership `[effective_from, effective_to)` (half-open):
  constituent from effective_from inclusive up to effective_to exclusive
  (`effective_to IS NULL` denotes ongoing membership). Enforced both
  transactionally and via PostgreSQL GiST ExcludeConstraint `excl_index_constituents_no_overlap`.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from backend.app.data.ingestion.instrument_loader import normalize_isin
from backend.app.database.models.instrument import (
    Exchange,
    ExchangeListing,
    IndexConstituent,
    Instrument,
    ListingStatus,
)

_WEIGHT_Q = Decimal("0.0001")
VALID_PROVENANCE_TIERS = {"synthetic", "local_unverified", "official_feed"}


def resolve_provenance_flags(
    *,
    is_synthetic: bool = False,
    is_official_feed: bool = False,
    provenance_tier: str | None = None,
) -> tuple[str, bool, bool]:
    """Validate and normalize `(provenance_tier, is_official_feed, is_synthetic)` strictly."""
    if is_synthetic and is_official_feed:
        raise ValueError("Synthetic datasets can never be marked is_official_feed=True")
    if provenance_tier is not None:
        clean_tier = provenance_tier.strip().lower()
        if clean_tier not in VALID_PROVENANCE_TIERS:
            raise ValueError(
                f"Invalid provenance_tier={provenance_tier!r}; allowed={sorted(VALID_PROVENANCE_TIERS)}"
            )
    elif is_synthetic:
        clean_tier = "synthetic"
    elif is_official_feed:
        clean_tier = "official_feed"
    else:
        clean_tier = "local_unverified"

    if is_synthetic and clean_tier != "synthetic":
        raise ValueError("is_synthetic=True requires provenance_tier='synthetic'")
    if is_official_feed and clean_tier != "official_feed":
        raise ValueError("is_official_feed=True requires provenance_tier='official_feed'")
    if clean_tier == "synthetic":
        is_synthetic = True
        is_official_feed = False
    elif clean_tier == "official_feed":
        is_official_feed = True
        is_synthetic = False
    else:
        is_synthetic = False
        is_official_feed = False
    return clean_tier, is_official_feed, is_synthetic


def assert_matching_row_provenance(
    existing: Any,
    *,
    dataset_label: str,
    identity_desc: str,
    source: str | None = None,
    provenance_tier: str | None = None,
    is_official_feed: bool | None = None,
    is_synthetic: bool = False,
) -> None:
    """Fail closed when a duplicate-skip row conflicts on source, synthetic, or feed provenance."""
    ex_synth = bool(getattr(existing, "is_synthetic", False))
    if ex_synth != bool(is_synthetic):
        raise ValueError(
            f"Provenance conflict for {dataset_label} ({identity_desc}): "
            f"existing is_synthetic={ex_synth} vs incoming is_synthetic={bool(is_synthetic)}"
        )

    ex_source = getattr(existing, "source", None)
    if source is not None and ex_source is not None and str(ex_source).strip() != source.strip():
        raise ValueError(
            f"Provenance conflict for {dataset_label} ({identity_desc}): "
            f"existing source={ex_source!r} vs incoming source={source!r}"
        )

    if hasattr(existing, "provenance_tier") and provenance_tier is not None:
        if str(getattr(existing, "provenance_tier", "")) != provenance_tier:
            raise ValueError(
                f"Provenance conflict for {dataset_label} ({identity_desc}): "
                f"existing provenance_tier={getattr(existing, 'provenance_tier', None)!r} "
                f"vs incoming {provenance_tier!r}"
            )

    if hasattr(existing, "is_official_feed") and is_official_feed is not None:
        if bool(getattr(existing, "is_official_feed", False)) != bool(is_official_feed):
            raise ValueError(
                f"Provenance conflict for {dataset_label} ({identity_desc}): "
                f"existing is_official_feed={bool(getattr(existing, 'is_official_feed', False))} "
                f"vs incoming {bool(is_official_feed)}"
            )


def is_instrument_eligible_on_date(
    inst: Instrument,
    as_of: date,
    *,
    include_synthetic: bool = False,
) -> bool:
    """Evaluate point-in-time universe eligibility on `as_of` without survivorship bias."""
    if inst.is_synthetic and not include_synthetic:
        return False
    if inst.listed_date is not None and as_of < inst.listed_date:
        return False
    if inst.delisted_date is not None:
        return as_of <= inst.delisted_date
    status_val = (
        inst.listing_status.value
        if isinstance(inst.listing_status, ListingStatus)
        else str(inst.listing_status)
    )
    return status_val not in {ListingStatus.DELISTED.value, ListingStatus.MERGED.value}


def historical_eligibility_clause(
    as_of: date,
    *,
    include_synthetic: bool = False,
) -> ColumnElement[bool]:
    """SQLAlchemy filter enforcing survivorship-aware eligibility on `as_of`."""
    clauses: list[ColumnElement[bool]] = [
        or_(Instrument.listed_date.is_(None), Instrument.listed_date <= as_of),
        or_(
            and_(Instrument.delisted_date.is_not(None), Instrument.delisted_date >= as_of),
            and_(
                Instrument.delisted_date.is_(None),
                Instrument.listing_status.notin_([ListingStatus.DELISTED, ListingStatus.MERGED]),
            ),
        ),
    ]
    if not include_synthetic:
        clauses.append(Instrument.is_synthetic.is_(False))
    return and_(*clauses)


def intervals_overlap(
    start_a: date,
    end_a: date | None,
    start_b: date,
    end_b: date | None,
) -> bool:
    """Return True iff half-open intervals `[start_a, end_a)` and `[start_b, end_b)` intersect."""
    a_before_b_end = end_b is None or start_a < end_b
    b_before_a_end = end_a is None or start_b < end_a
    return a_before_b_end and b_before_a_end


def _ensure_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(UTC)
    if dt.tzinfo is None:
        raise ValueError("retrieved_at must be timezone-aware (UTC)")
    return dt.astimezone(UTC)


def _resolve_instrument_id(session: Session, raw: dict[str, Any]) -> int:
    if raw.get("instrument_id") is not None:
        iid = int(raw["instrument_id"])
        inst = session.get(Instrument, iid)
        if inst is None:
            raise ValueError(f"Unknown instrument_id={iid}")
        return inst.id

    raw_isin = raw.get("isin")
    if raw_isin:
        isin = normalize_isin(str(raw_isin))
        if isin is None:
            raise ValueError(f"Invalid ISIN {raw_isin!r}")
        inst = session.execute(select(Instrument).where(Instrument.isin == isin)).scalar_one_or_none()
        if inst is None:
            raise ValueError(f"No registered instrument found for ISIN {isin}")
        return inst.id

    symbol = str(raw.get("symbol") or "").strip().upper()
    if not symbol:
        raise ValueError("Constituent record requires instrument_id, isin, or symbol")
    raw_exch = raw.get("exchange", Exchange.NSE)
    exch = raw_exch if isinstance(raw_exch, Exchange) else Exchange(str(raw_exch).strip().upper())
    listing = session.execute(
        select(ExchangeListing).where(ExchangeListing.exchange == exch, ExchangeListing.symbol == symbol)
    ).scalar_one_or_none()
    if listing is None:
        raise ValueError(f"No registered listing found for {exch.value}:{symbol}")
    return listing.instrument_id


def ingest_index_constituents(
    session: Session,
    index_name: str,
    records: Sequence[dict[str, Any]],
    *,
    source: str,
    retrieved_at: datetime | None = None,
    is_official_feed: bool = False,
    is_synthetic: bool = False,
    provenance_tier: str | None = None,
    fail_on_error: bool = True,
) -> dict[str, Any]:
    """Validate and idempotently ingest non-overlapping index constituent intervals `[from, to)`."""
    clean_index = index_name.strip().upper() if isinstance(index_name, str) else ""
    if not clean_index:
        raise ValueError("index_name must be a non-empty string")
    clean_source = source.strip() if isinstance(source, str) else ""
    if not clean_source:
        raise ValueError("source provenance must be a non-empty string")
    ts = _ensure_utc(retrieved_at)
    tier, official_flag, synth_flag = resolve_provenance_flags(
        is_synthetic=is_synthetic,
        is_official_feed=is_official_feed,
        provenance_tier=provenance_tier,
    )

    summary: dict[str, Any] = {"inserted": 0, "skipped": 0, "rejected": []}

    existing_rows = list(
        session.execute(
            select(IndexConstituent).where(IndexConstituent.index_name == clean_index)
        ).scalars().all()
    )
    by_inst: dict[int, list[IndexConstituent]] = {}
    for row in existing_rows:
        by_inst.setdefault(row.instrument_id, []).append(row)

    for idx, raw in enumerate(records):
        try:
            row_idx_name = str(raw.get("index_name") or clean_index).strip().upper()
            if row_idx_name != clean_index:
                raise ValueError(f"Row index_name {row_idx_name!r} != target {clean_index!r}")

            iid = _resolve_instrument_id(session, raw)
            eff_from = raw.get("effective_from")
            eff_to = raw.get("effective_to")
            if not isinstance(eff_from, date) or isinstance(eff_from, datetime):
                raise ValueError(f"effective_from must be a date (not datetime), got {eff_from!r}")
            if eff_to is not None:
                if not isinstance(eff_to, date) or isinstance(eff_to, datetime):
                    raise ValueError(
                        f"effective_to must be a date or None (not datetime), got {eff_to!r}"
                    )
                if eff_to <= eff_from:
                    raise ValueError(
                        f"Half-open interval [{eff_from}, {eff_to}) requires effective_to > effective_from"
                    )

            raw_w = raw.get("weight")
            weight_dec: Decimal | None = None
            if raw_w is not None:
                if isinstance(raw_w, bool):
                    raise ValueError("weight cannot be boolean")
                w_cand = (raw_w if isinstance(raw_w, Decimal) else Decimal(str(raw_w))).quantize(
                    _WEIGHT_Q, rounding=ROUND_HALF_UP
                )
                if not w_cand.is_finite() or w_cand < Decimal("0") or w_cand > Decimal("100"):
                    raise ValueError(f"weight={w_cand} outside [0, 100]")
                weight_dec = w_cand

            # Idempotent exact match check vs overlapping conflict rejection
            exact_dup = False
            for existing in by_inst.get(iid, []):
                if (
                    existing.effective_from == eff_from
                    and existing.effective_to == eff_to
                    and existing.weight == weight_dec
                ):
                    exact_dup = True
                    break
                if intervals_overlap(eff_from, eff_to, existing.effective_from, existing.effective_to):
                    raise ValueError(
                        f"Overlapping constituent interval for {clean_index} instrument_id={iid}: "
                        f"[{eff_from}, {eff_to}) overlaps existing "
                        f"[{existing.effective_from}, {existing.effective_to})"
                    )

            if exact_dup:
                dup_row = next(
                    ex
                    for ex in by_inst.get(iid, [])
                    if ex.effective_from == eff_from
                    and ex.effective_to == eff_to
                    and ex.weight == weight_dec
                )
                assert_matching_row_provenance(
                    dup_row,
                    dataset_label="index_constituents",
                    identity_desc=f"{clean_index} instrument_id={iid} [{eff_from}, {eff_to})",
                    source=clean_source,
                    provenance_tier=tier,
                    is_official_feed=official_flag,
                    is_synthetic=synth_flag,
                )
                summary["skipped"] += 1
                continue

            entry = IndexConstituent(
                index_name=clean_index,
                instrument_id=iid,
                effective_from=eff_from,
                effective_to=eff_to,
                weight=weight_dec,
                source=clean_source,
                provenance_tier=tier,
                is_official_feed=official_flag,
                is_synthetic=synth_flag,
                retrieved_at=ts,
            )
            session.add(entry)
            by_inst.setdefault(iid, []).append(entry)
            summary["inserted"] += 1
        except (ValueError, ArithmeticError) as exc:
            msg = f"Row {idx}: {exc}"
            if fail_on_error:
                raise ValueError(msg) from exc
            summary["rejected"].append(msg)

    if summary["inserted"] > 0:
        session.flush()
    return summary


def get_eligible_instruments(
    session: Session,
    as_of: date,
    *,
    index_name: str | None = None,
    include_synthetic: bool = False,
) -> list[Instrument]:
    """Query historically eligible instruments as of `as_of`, optionally restricted to an index."""
    stmt = select(Instrument).where(
        historical_eligibility_clause(as_of, include_synthetic=include_synthetic)
    )
    if index_name is not None:
        clean_idx = index_name.strip().upper()
        stmt = stmt.join(
            IndexConstituent, IndexConstituent.instrument_id == Instrument.id
        ).where(
            IndexConstituent.index_name == clean_idx,
            IndexConstituent.effective_from <= as_of,
            or_(IndexConstituent.effective_to.is_(None), IndexConstituent.effective_to > as_of),
        )
        if not include_synthetic:
            stmt = stmt.where(IndexConstituent.is_synthetic.is_(False))
    stmt = stmt.order_by(Instrument.id.asc())
    return list(session.execute(stmt).scalars().all())


def get_index_constituents_as_of(
    session: Session,
    index_name: str,
    as_of: date,
    *,
    include_synthetic: bool = False,
) -> list[tuple[IndexConstituent, Instrument]]:
    """Fetch constituent membership rows and instruments active in `index_name` on `as_of`."""
    clean_idx = index_name.strip().upper()
    stmt = (
        select(IndexConstituent, Instrument)
        .join(Instrument, Instrument.id == IndexConstituent.instrument_id)
        .where(
            IndexConstituent.index_name == clean_idx,
            IndexConstituent.effective_from <= as_of,
            or_(IndexConstituent.effective_to.is_(None), IndexConstituent.effective_to > as_of),
            historical_eligibility_clause(as_of, include_synthetic=include_synthetic),
        )
        .order_by(IndexConstituent.weight.desc().nulls_last(), Instrument.id.asc())
    )
    if not include_synthetic:
        stmt = stmt.where(IndexConstituent.is_synthetic.is_(False))
    return [(row[0], row[1]) for row in session.execute(stmt).all()]
