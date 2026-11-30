"""
StockPile — Point-in-Time Fundamental Filing Lineage Loader & Selector (Stage 1.2)

Enforces:
- Revision-aware identity `(instrument_id, fiscal_year, fiscal_quarter, filing_revision, is_consolidated)`
- Immutable first-reported filings (restatements insert new revisions, never overwrite)
- Separate standalone (`is_consolidated=False`) vs consolidated (`is_consolidated=True`) tracks
- Strict `published_at` point-in-time visibility with Indian post-15:30 IST next-trading-session alignment
- Explicit handling of legacy rows lacking `published_at` without fabricating timestamps
"""
from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from datetime import UTC, date, datetime, time
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal

import numpy as np
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from backend.app.core.market_calendar import IST, IndianMarketCalendar
from backend.app.data.ingestion.universe import assert_matching_row_provenance
from backend.app.data.validation.validators import FundamentalValidator
from backend.app.database.models.fundamental import Fundamental
from backend.app.database.models.instrument import Instrument

FUNDAMENTAL_MARKET_CUTOFF_IST = time(15, 30)
_CALENDAR = IndianMarketCalendar()
_UNIT_KEYS = ("monetary_unit", "currency_unit", "unit", "scale", "reporting_unit")


def validate_inr_monetary_unit(raw: Any, *, field_context: str = "fundamental payload") -> str:
    """Enforce normalized INR-only monetary units without silent Lakhs/Crores scaling."""
    if raw is None:
        return "INR"
    text = str(raw).strip().upper()
    if not text:
        return "INR"
    if text != "INR":
        raise ValueError(
            f"Unsupported monetary unit {raw!r} in {field_context}; "
            "StockPile accepts normalized INR values only and rejects Lakhs/Crores/foreign units"
        )
    return "INR"

_DECIMAL_SPECS: dict[str, Decimal] = {
    "revenue": Decimal("0.01"),
    "gross_profit": Decimal("0.01"),
    "operating_profit": Decimal("0.01"),
    "net_profit": Decimal("0.01"),
    "eps": Decimal("0.0001"),
    "total_assets": Decimal("0.01"),
    "current_assets": Decimal("0.01"),
    "current_liabilities": Decimal("0.01"),
    "long_term_debt": Decimal("0.01"),
    "total_liabilities": Decimal("0.01"),
    "retained_earnings": Decimal("0.01"),
    "operating_cash_flow": Decimal("0.01"),
    "shares_outstanding": Decimal("0.01"),
    "book_value": Decimal("0.0001"),
    "roe": Decimal("0.0001"),
    "roce": Decimal("0.0001"),
    "debt_to_equity": Decimal("0.0001"),
    "operating_margin": Decimal("0.0001"),
    "free_cash_flow": Decimal("0.01"),
    "promoter_holding_pct": Decimal("0.01"),
    "promoter_pledge_pct": Decimal("0.01"),
    "dividend_yield": Decimal("0.0001"),
    "pe_ratio": Decimal("0.0001"),
    "pb_ratio": Decimal("0.0001"),
    "ev_ebitda": Decimal("0.0001"),
    "current_ratio": Decimal("0.0001"),
    "interest_coverage": Decimal("0.0001"),
}

_COMPARE_FIELDS = (
    "period_end_date",
    "published_at",
    "is_consolidated",
    "is_restated",
    "is_synthetic",
    *_DECIMAL_SPECS.keys(),
)


def _coerce_bool_strict(val: Any, field_name: str, *, default: bool) -> bool:
    if val is None:
        return default
    if isinstance(val, bool | np.bool_):
        return bool(val)
    raise ValueError(f"'{field_name}' must be a boolean, got {val!r}")


def _normalize_observed_sessions(
    observed_sessions: Sequence[date] | None,
) -> tuple[list[date], set[date]] | None:
    if observed_sessions is None or len(observed_sessions) == 0:
        return None
    ordered = sorted(set(observed_sessions))
    return ordered, set(ordered)


def _resolve_pub_date_precomputed(
    published_at: datetime,
    cal: IndianMarketCalendar,
    session_grid: tuple[list[date], set[date]] | None,
) -> date:
    if not isinstance(published_at, datetime) or published_at.tzinfo is None:
        raise ValueError("published_at must be a timezone-aware datetime")
    dt_ist = published_at.astimezone(IST)
    pub_date = dt_ist.date()
    pub_time = dt_ist.time()
    if session_grid is not None:
        ordered, session_set = session_grid
        if pub_date in session_set and pub_time < FUNDAMENTAL_MARKET_CUTOFF_IST:
            return pub_date
        if pub_date < ordered[0]:
            # Preserve true pre-grid actionable session instead of clamping forward to ordered[0]
            if not cal.is_trading_day(pub_date) or pub_time >= FUNDAMENTAL_MARKET_CUTOFF_IST:
                return cal.next_trading_day(pub_date)
            return pub_date
        idx = bisect_right(ordered, pub_date)
        if idx < len(ordered):
            return ordered[idx]
        return cal.next_trading_day(pub_date)
    if not cal.is_trading_day(pub_date) or pub_time >= FUNDAMENTAL_MARKET_CUTOFF_IST:
        return cal.next_trading_day(pub_date)
    return pub_date


def effective_publication_trading_date(
    published_at: datetime,
    calendar: IndianMarketCalendar | None = None,
    *,
    observed_sessions: Sequence[date] | None = None,
) -> date:
    """Resolve the first NSE trading session on which a filing becomes publicly actionable.

    Filings released on a non-trading day or at/after 15:30 IST become actionable
    on the next NSE trading session. When `observed_sessions` is provided, resolution
    follows observed exchange session history cleanly outside 2024-2027 holiday tables.
    """
    cal = calendar or _CALENDAR
    grid = _normalize_observed_sessions(observed_sessions)
    return _resolve_pub_date_precomputed(published_at, cal, grid)


def _parse_date_required(raw: Any, field_name: str) -> date:
    if isinstance(raw, datetime):
        raise ValueError(f"'{field_name}' must be a calendar date, not datetime")
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str) and raw.strip():
        return date.fromisoformat(raw.strip())
    raise ValueError(f"missing or invalid date '{field_name}'")


def _parse_published_at(raw: Any, *, allow_none: bool) -> datetime | None:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if allow_none:
            return None
        raise ValueError("published_at is required for point-in-time fundamental ingestion")
    if isinstance(raw, datetime):
        if raw.tzinfo is None:
            raise ValueError("published_at must be timezone-aware")
        return raw.astimezone(UTC)
    if isinstance(raw, str):
        dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            raise ValueError("published_at must include timezone offset")
        return dt.astimezone(UTC)
    raise ValueError(f"unsupported published_at type: {type(raw).__name__}")


def _to_quantized_decimal(val: Any, field_name: str, quantum: Decimal) -> Decimal | None:
    if val is None:
        return None
    if isinstance(val, bool | np.bool_):
        raise ValueError(f"{field_name}: boolean not allowed")
    try:
        dec = Decimal(str(val).strip() if isinstance(val, str) else str(val))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field_name}: invalid decimal {val!r}") from exc
    if not dec.is_finite():
        raise ValueError(f"{field_name}: non-finite decimal {val!r}")
    return dec.quantize(quantum, rounding=ROUND_HALF_UP)


def _row_matches_payload(existing: Fundamental, normalized: dict[str, Any]) -> bool:
    for key in _COMPARE_FIELDS:
        if getattr(existing, key) != normalized[key]:
            return False
    return True


def ingest_fundamentals(
    session: Session,
    instrument_id: int,
    records: Sequence[dict[str, Any]],
    *,
    source: str = "local_csv_unverified",
    retrieved_at: datetime | None = None,
    is_synthetic: bool = False,
    allow_missing_published_at: bool = False,
    allow_revision_gap: bool = False,
) -> dict[str, Any]:
    """Ingest non-overwriting fundamental filings with strict restatement lineage checks."""
    clean_source = source.strip()
    if not clean_source:
        raise ValueError("source must be non-empty")
    if session.get(Instrument, instrument_id) is None:
        raise ValueError(f"Unknown instrument_id={instrument_id}")

    if retrieved_at is None:
        ret_utc = datetime.now(UTC)
    else:
        if retrieved_at.tzinfo is None:
            raise ValueError("retrieved_at must be timezone-aware")
        ret_utc = retrieved_at.astimezone(UTC)

    validator = FundamentalValidator()
    inserted = 0
    skipped = 0

    for idx, raw in enumerate(records, start=1):
        for uk in _UNIT_KEYS:
            if uk in raw and raw[uk] is not None and str(raw[uk]).strip():
                validate_inr_monetary_unit(raw[uk], field_context=f"Record {idx} ({uk})")
        val_res = validator.validate(raw)
        if not val_res.valid:
            raise ValueError(f"Record {idx}: " + "; ".join(val_res.errors))

        fy_raw = raw.get("fiscal_year")
        if isinstance(fy_raw, bool) or not isinstance(fy_raw, int) or fy_raw < 1900:
            raise ValueError(f"Record {idx}: invalid fiscal_year={fy_raw!r}")
        fq = raw.get("fiscal_quarter")
        rev = raw.get("filing_revision", 1)
        if isinstance(rev, bool) or not isinstance(rev, int) or rev < 1:
            raise ValueError(f"Record {idx}: filing_revision must be integer >= 1")
        is_consol = _coerce_bool_strict(
            raw.get("is_consolidated"), "is_consolidated", default=True
        )
        is_restated = _coerce_bool_strict(
            raw.get("is_restated"), "is_restated", default=(rev > 1)
        )
        if rev == 1 and is_restated:
            raise ValueError(f"Record {idx}: filing_revision=1 cannot set is_restated=True")

        period_end = _parse_date_required(raw.get("period_end_date"), "period_end_date")
        pub_dt = _parse_published_at(raw.get("published_at"), allow_none=allow_missing_published_at)
        if pub_dt is not None and pub_dt.astimezone(IST).date() < period_end:
            raise ValueError(
                f"Record {idx}: published_at ({pub_dt.astimezone(IST).date()}) < period_end_date ({period_end})"
            )

        normalized: dict[str, Any] = {
            "instrument_id": instrument_id,
            "fiscal_year": fy_raw,
            "fiscal_quarter": fq,
            "filing_revision": rev,
            "is_consolidated": is_consol,
            "is_restated": is_restated,
            "is_synthetic": bool(is_synthetic),
            "period_end_date": period_end,
            "published_at": pub_dt,
            "source": clean_source,
            "retrieved_at": ret_utc,
            "source_url": str(raw["source_url"]).strip()[:512] if raw.get("source_url") else None,
        }
        for col, quantum in _DECIMAL_SPECS.items():
            normalized[col] = _to_quantized_decimal(raw.get(col), col, quantum)

        fq_clause = (
            Fundamental.fiscal_quarter.is_(None)
            if fq is None
            else Fundamental.fiscal_quarter == fq
        )
        siblings = (
            session.execute(
                select(Fundamental)
                .where(
                    Fundamental.instrument_id == instrument_id,
                    Fundamental.fiscal_year == fy_raw,
                    fq_clause,
                    Fundamental.is_consolidated.is_(is_consol),
                )
                .order_by(Fundamental.filing_revision.asc())
            )
            .scalars()
            .all()
        )

        same_rev = next((s for s in siblings if s.filing_revision == rev), None)
        if same_rev is not None:
            if _row_matches_payload(same_rev, normalized):
                assert_matching_row_provenance(
                    same_rev,
                    dataset_label="fundamentals",
                    identity_desc=f"instrument_id={instrument_id}, FY={fy_raw}, Q={fq}, rev={rev}",
                    source=clean_source,
                    is_synthetic=bool(is_synthetic),
                )
                skipped += 1
                continue
            raise ValueError(
                f"Record {idx}: conflicting values for existing filing_revision={rev} "
                f"(FY={fy_raw}, Q={fq}, consolidated={is_consol}); increment filing_revision for restatements"
            )

        if siblings:
            max_existing = max(s.filing_revision for s in siblings)
            if rev < max_existing:
                raise ValueError(
                    f"Record {idx}: cannot insert revision={rev} below existing max revision={max_existing}"
                )
            if not allow_revision_gap and rev != max_existing + 1:
                raise ValueError(
                    f"Record {idx}: expected sequential filing_revision={max_existing + 1}, got {rev}"
                )
            if pub_dt is not None:
                for prev in siblings:
                    if prev.published_at is not None and pub_dt < prev.published_at:
                        raise ValueError(
                            f"Record {idx}: revision={rev} published_at ({pub_dt.isoformat()}) "
                            f"precedes prior revision={prev.filing_revision} ({prev.published_at.isoformat()})"
                        )
        elif not allow_revision_gap and rev > 1:
            raise ValueError(
                f"Record {idx}: initial ingested filing must be revision=1 before inserting revision={rev}"
            )

        session.add(Fundamental(**normalized))
        session.flush()
        inserted += 1

    return {"inserted": inserted, "skipped": skipped}


def _extract_attr(row: Any, key: str) -> Any:
    return row[key] if isinstance(row, dict) else getattr(row, key, None)


def select_point_in_time_fundamentals(
    filings: Sequence[Any],
    as_of_date: date,
    *,
    consolidation_mode: Literal["consolidated", "standalone", "prefer_consolidated"] = "consolidated",
    include_synthetic: bool = False,
    allow_legacy_without_published_at: bool = False,
    calendar: IndianMarketCalendar | None = None,
    observed_sessions: Sequence[date] | None = None,
) -> tuple[list[Any], list[str]]:
    """Select visible per-period fundamental filings strictly available on `as_of_date`.

    Applies post-15:30 IST next-trading-session cutoff, separates standalone from
    consolidated tracks, picks the highest visible `filing_revision` per period,
    and explicitly flags legacy rows missing `published_at`.
    """
    if isinstance(as_of_date, datetime):
        raise ValueError("as_of_date must be a calendar date, not datetime")
    if consolidation_mode not in ("consolidated", "standalone", "prefer_consolidated"):
        raise ValueError(f"Unsupported consolidation_mode={consolidation_mode!r}")

    cal = calendar or _CALENDAR
    session_grid = _normalize_observed_sessions(observed_sessions)
    warnings: list[str] = []
    skipped_legacy = 0
    legacy_used = 0
    visible: list[Any] = []

    for row in filings:
        if bool(_extract_attr(row, "is_synthetic")) and not include_synthetic:
            continue

        row_consol = _extract_attr(row, "is_consolidated")
        is_consol = True if row_consol is None else bool(row_consol)
        if consolidation_mode == "consolidated" and not is_consol:
            continue
        if consolidation_mode == "standalone" and is_consol:
            continue

        pub_at = _extract_attr(row, "published_at")
        pe_date = _extract_attr(row, "period_end_date")
        if pub_at is None:
            if not allow_legacy_without_published_at:
                skipped_legacy += 1
                continue
            if pe_date is not None and pe_date <= as_of_date:
                legacy_used += 1
                visible.append(row)
            continue

        eff_date = _resolve_pub_date_precomputed(pub_at, cal, session_grid)
        if eff_date <= as_of_date:
            visible.append(row)

    if skipped_legacy > 0:
        warnings.append(
            f"Excluded {skipped_legacy} legacy fundamental row(s) with NULL published_at from PIT selection"
        )
    if legacy_used > 0:
        warnings.append(
            f"NON_PIT_LEGACY_ROW: included {legacy_used} legacy row(s) without published_at using period_end_date fallback"
        )

    best_by_period: dict[tuple[Any, Any], Any] = {}
    for row in visible:
        fy = _extract_attr(row, "fiscal_year")
        fq = _extract_attr(row, "fiscal_quarter")
        key = (fy, fq)
        rev = int(_extract_attr(row, "filing_revision") or 1)
        is_c = bool(True if _extract_attr(row, "is_consolidated") is None else _extract_attr(row, "is_consolidated"))
        pub = _extract_attr(row, "published_at") or datetime.min.replace(tzinfo=UTC)
        rank = (1 if is_c else 0, rev, pub)

        current = best_by_period.get(key)
        if current is None:
            best_by_period[key] = row
            continue
        cur_rev = int(_extract_attr(current, "filing_revision") or 1)
        cur_c = bool(True if _extract_attr(current, "is_consolidated") is None else _extract_attr(current, "is_consolidated"))
        cur_pub = _extract_attr(current, "published_at") or datetime.min.replace(tzinfo=UTC)
        cur_rank = (1 if cur_c else 0, cur_rev, cur_pub)
        if rank > cur_rank:
            best_by_period[key] = row

    selected = sorted(
        best_by_period.values(),
        key=lambda r: (
            _extract_attr(r, "period_end_date") or date.min,
            int(_extract_attr(r, "fiscal_year") or 0),
            int(_extract_attr(r, "fiscal_quarter") or 0),
        ),
        reverse=True,
    )
    if any(bool(_extract_attr(r, "is_synthetic")) for r in selected):
        warnings.append(
            "SYNTHETIC_FUNDAMENTAL_DATA: Selection includes synthetic fundamental fixtures (is_synthetic=True)"
        )
    return selected, warnings


def get_point_in_time_fundamentals(
    session: Session,
    instrument_id: int,
    as_of_date: date,
    *,
    consolidation_mode: Literal["consolidated", "standalone", "prefer_consolidated"] = "consolidated",
    include_synthetic: bool = False,
    allow_legacy_without_published_at: bool = False,
    calendar: IndianMarketCalendar | None = None,
    observed_sessions: Sequence[date] | None = None,
) -> tuple[list[Fundamental], list[str]]:
    """Query PostgreSQL `fundamentals` and apply point-in-time revision/visibility rules."""
    filters = [Fundamental.instrument_id == instrument_id]
    if not include_synthetic:
        filters.append(Fundamental.is_synthetic.is_(False))
    rows = session.execute(select(Fundamental).where(and_(*filters))).scalars().all()
    selected, warnings = select_point_in_time_fundamentals(
        rows,
        as_of_date,
        consolidation_mode=consolidation_mode,
        include_synthetic=include_synthetic,
        allow_legacy_without_published_at=allow_legacy_without_published_at,
        calendar=calendar,
        observed_sessions=observed_sessions,
    )
    return selected, warnings
