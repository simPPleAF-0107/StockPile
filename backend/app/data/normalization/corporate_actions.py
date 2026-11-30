"""
StockPile — Corporate Actions Validation, Cash-Dividend Policy & DB Ingestion (Stage 1.2)

Enforces strict validation for corporate actions (`SPLIT`, `BONUS`, `DIVIDEND`,
`RIGHTS`, `MERGER`, `SYMBOL_CHANGE`), never infers missing ratios or amounts,
guards against duplicates/conflicts, and separates cash-dividend payout accounting
from research total-return price normalization.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.data.ingestion.instrument_loader import normalize_isin
from backend.app.data.ingestion.universe import resolve_provenance_flags
from backend.app.database.models.instrument import Exchange, ExchangeListing, Instrument
from backend.app.database.models.market_data import CorporateAction, CorporateActionType

VALID_CORPORATE_ACTION_TYPES = frozenset(e.value for e in CorporateActionType)
DIVIDEND_CASH_POLICY_VERSION = "ex_date_minus_one_holding-v1.0"
_RATIO_Q = Decimal("0.000001")
_CASH_DEC_4 = Decimal("0.0001")
_PAISE_Q = Decimal("0.01")


@dataclass
class CorporateActionValidationResult:
    valid: bool = True
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    valid_records: list[dict[str, Any]] = field(default_factory=list)
    rejected_count: int = 0


@dataclass(frozen=True)
class DividendCashCredit:
    """Cash dividend credit due to an eligible holding (strictly separate from fill prices)."""

    instrument_id: int | None
    symbol: str | None
    ex_date: date
    credit_date: date
    eligible_shares: int
    dividend_per_share: Decimal
    cash_credit_inr: Decimal
    policy: str = DIVIDEND_CASH_POLICY_VERSION
    is_synthetic: bool = False
    source: str | None = None


def _coerce_date_strict(raw: Any, field_name: str, *, allow_none: bool = False) -> date | None:
    if raw is None or (isinstance(raw, float) and math.isnan(raw)):
        if allow_none:
            return None
        raise ValueError(f"missing required date field '{field_name}'")
    if isinstance(raw, datetime):
        raise ValueError(f"'{field_name}' must be a calendar date, not datetime")
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            if allow_none:
                return None
            raise ValueError(f"missing required date field '{field_name}'")
        try:
            return date.fromisoformat(text)
        except ValueError as exc:
            raise ValueError(f"invalid ISO date in '{field_name}': {text!r}") from exc
    raise ValueError(f"unsupported date type in '{field_name}': {type(raw).__name__}")


def _coerce_decimal_strict(
    raw: Any,
    field_name: str,
    *,
    quantum: Decimal | None = None,
    allow_none: bool = False,
) -> Decimal | None:
    if raw is None:
        if allow_none:
            return None
        raise ValueError(f"missing required numeric field '{field_name}'")
    if isinstance(raw, bool | np.bool_):
        raise ValueError(f"boolean not permitted in '{field_name}'")
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            if allow_none:
                return None
            raise ValueError(f"missing required numeric field '{field_name}'")
        if text.lower() in {"true", "false", "nan", "inf", "+inf", "-inf", "infinity", "-infinity"}:
            raise ValueError(f"non-finite or boolean value in '{field_name}': {text!r}")
        src: Any = text
    else:
        if isinstance(raw, float) and not math.isfinite(raw):
            raise ValueError(f"non-finite value in '{field_name}': {raw!r}")
        src = str(raw)
    try:
        dec = Decimal(src)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"invalid numeric value in '{field_name}': {raw!r}") from exc
    if not dec.is_finite():
        raise ValueError(f"non-finite numeric value in '{field_name}': {raw!r}")
    if quantum is not None:
        return dec.quantize(quantum, rounding=ROUND_HALF_UP)
    return dec


def _coerce_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(UTC)
    if dt.tzinfo is None:
        raise ValueError("retrieved_at must be timezone-aware (UTC)")
    return dt.astimezone(UTC)


def bonus_terms_to_ratio(
    bonus_shares: Decimal | int | str, existing_shares: Decimal | int | str
) -> tuple[Decimal, Decimal]:
    """Convert bonus terms (e.g., 1 bonus for 1 held) to share expansion `(numerator, denominator)`."""
    bonus_d = _coerce_decimal_strict(bonus_shares, "bonus_shares")
    held_d = _coerce_decimal_strict(existing_shares, "existing_shares")
    assert bonus_d is not None and held_d is not None
    if bonus_d <= 0 or held_d <= 0:
        raise ValueError("bonus_shares and existing_shares must be strictly positive")
    num = (held_d + bonus_d).quantize(_RATIO_Q, rounding=ROUND_HALF_UP)
    den = held_d.quantize(_RATIO_Q, rounding=ROUND_HALF_UP)
    return num, den


def compute_action_ratio(ratio_numerator: Any, ratio_denominator: Any) -> Decimal:
    """Compute exact finite share-expansion ratio `R = numerator / denominator`."""
    num = _coerce_decimal_strict(ratio_numerator, "ratio_numerator")
    den = _coerce_decimal_strict(ratio_denominator, "ratio_denominator")
    assert num is not None and den is not None
    if num <= 0 or den <= 0:
        raise ValueError("ratio_numerator and ratio_denominator must be strictly positive")
    ratio = num / den
    if not ratio.is_finite() or ratio <= 0:
        raise ValueError(f"invalid corporate action ratio {num}/{den}")
    return ratio


def _validate_single_action(raw: dict[str, Any]) -> dict[str, Any]:
    raw_type = raw.get("action_type")
    if isinstance(raw_type, CorporateActionType):
        action_type = raw_type
    else:
        type_str = str(raw_type or "").strip().upper()
        if not type_str or type_str not in VALID_CORPORATE_ACTION_TYPES:
            raise ValueError(f"unsupported corporate action_type={raw_type!r}")
        action_type = CorporateActionType(type_str)

    ex_date = _coerce_date_strict(raw.get("ex_date"), "ex_date")
    record_date = _coerce_date_strict(raw.get("record_date"), "record_date", allow_none=True)
    assert ex_date is not None
    if record_date is not None and record_date < ex_date:
        raise ValueError(f"record_date ({record_date}) precedes ex_date ({ex_date})")

    num = _coerce_decimal_strict(
        raw.get("ratio_numerator"), "ratio_numerator", quantum=_RATIO_Q, allow_none=True
    )
    den = _coerce_decimal_strict(
        raw.get("ratio_denominator"), "ratio_denominator", quantum=_RATIO_Q, allow_none=True
    )
    cash = _coerce_decimal_strict(
        raw.get("cash_amount"), "cash_amount", quantum=_CASH_DEC_4, allow_none=True
    )
    notes_raw = raw.get("notes")
    notes = str(notes_raw).strip()[:256] if notes_raw is not None and str(notes_raw).strip() else None

    if (num is None) != (den is None):
        raise ValueError("ratio_numerator and ratio_denominator must either both be set or both be None")
    if num is not None and num <= 0:
        raise ValueError(f"ratio_numerator must be strictly positive, got {num}")
    if den is not None and den <= 0:
        raise ValueError(f"ratio_denominator must be strictly positive, got {den}")
    if cash is not None and cash < 0:
        raise ValueError(f"cash_amount cannot be negative, got {cash}")

    if action_type == CorporateActionType.SPLIT:
        if num is None or den is None:
            raise ValueError("SPLIT requires both ratio_numerator and ratio_denominator")
        if cash is not None:
            raise ValueError("SPLIT does not accept cash_amount")
        if num == den:
            raise ValueError("SPLIT ratio cannot be 1:1 (no-op ratio)")
    elif action_type == CorporateActionType.BONUS:
        if num is None or den is None:
            raise ValueError("BONUS requires share-expansion ratio_numerator and ratio_denominator")
        if cash is not None:
            raise ValueError("BONUS does not accept cash_amount")
        if num <= den:
            raise ValueError(
                "BONUS expansion ratio R=numerator/denominator must exceed 1.0 "
                "(e.g., 1:1 bonus stores numerator=2, denominator=1)"
            )
    elif action_type == CorporateActionType.DIVIDEND:
        if cash is None or cash <= 0:
            raise ValueError("DIVIDEND requires strictly positive cash_amount")
        if num is not None or den is not None:
            raise ValueError("DIVIDEND does not accept ratio_numerator/ratio_denominator")
    elif action_type == CorporateActionType.RIGHTS:
        if num is None or den is None:
            raise ValueError("RIGHTS requires ratio_numerator and ratio_denominator")
    elif action_type == CorporateActionType.MERGER:
        if num is None and cash is None and notes is None:
            raise ValueError("MERGER requires swap ratios, cash consideration, or notes")
    elif action_type == CorporateActionType.SYMBOL_CHANGE:
        if num is not None or den is not None or cash is not None:
            raise ValueError("SYMBOL_CHANGE cannot include split ratios or cash_amount")
        if notes is None:
            raise ValueError("SYMBOL_CHANGE requires descriptive notes (e.g. old -> new symbol)")

    return {
        "instrument_id": raw.get("instrument_id"),
        "isin": raw.get("isin"),
        "symbol": str(raw["symbol"]).strip().upper() if raw.get("symbol") else None,
        "exchange": raw.get("exchange"),
        "action_type": action_type,
        "ex_date": ex_date,
        "record_date": record_date,
        "ratio_numerator": num,
        "ratio_denominator": den,
        "cash_amount": cash,
        "notes": notes,
    }


def validate_corporate_actions(
    records: Sequence[dict[str, Any]],
) -> CorporateActionValidationResult:
    """Validate corporate action dicts and detect batch-level duplicates or conflicts."""
    result = CorporateActionValidationResult()
    seen: dict[tuple[Any, CorporateActionType, date], dict[str, Any]] = {}

    for idx, raw in enumerate(records, start=1):
        try:
            cleaned = _validate_single_action(raw)
        except ValueError as exc:
            result.errors.append(f"Row {idx}: {exc}")
            result.rejected_count += 1
            continue

        identity_key: Any
        if cleaned["instrument_id"] is not None:
            identity_key = ("id", int(cleaned["instrument_id"]))
        elif cleaned["isin"] is not None:
            identity_key = ("isin", str(cleaned["isin"]).strip().upper())
        elif cleaned["symbol"] is not None:
            exch_str = str(cleaned["exchange"] or "NSE").strip().upper()
            identity_key = ("sym", cleaned["symbol"], exch_str)
        else:
            identity_key = ("default", "")

        dedup_key = (identity_key, cleaned["action_type"], cleaned["ex_date"])
        if dedup_key in seen:
            result.errors.append(
                f"Row {idx}: duplicate/conflicting {cleaned['action_type'].value} "
                f"on ex_date={cleaned['ex_date']}"
            )
            result.rejected_count += 1
            continue
        seen[dedup_key] = cleaned
        result.valid_records.append(cleaned)

    result.valid = len(result.errors) == 0
    return result


def compute_cash_dividend_payouts(
    actions: Sequence[dict[str, Any] | CorporateAction],
    holdings_before_ex_date: dict[date, int] | Sequence[tuple[date, int]] | int,
    *,
    credit_on_record_date: bool = True,
) -> list[DividendCashCredit]:
    """Compute cash-dividend credits strictly separate from price-adjustment logic.

    Policy (`ex_date_minus_one_holding-v1.0`): shares held prior to `ex_date`
    receive `eligible_shares * cash_amount` rounded `ROUND_HALF_UP` to paise
    (`0.01 INR`), credited on `record_date` (when present and enabled) else `ex_date`.
    """
    if isinstance(holdings_before_ex_date, bool):
        raise ValueError("holdings_before_ex_date cannot be boolean")
    if isinstance(holdings_before_ex_date, int):
        fixed_shares: int | None = max(0, int(holdings_before_ex_date))
        dated_holdings: dict[date, int] = {}
    elif isinstance(holdings_before_ex_date, dict):
        fixed_shares = None
        dated_holdings = dict(holdings_before_ex_date)
    else:
        fixed_shares = None
        dated_holdings = dict(holdings_before_ex_date)

    credits: list[DividendCashCredit] = []
    for item in actions:
        if isinstance(item, CorporateAction):
            act_type = item.action_type
            ex_d = item.ex_date
            rec_d = item.record_date
            cash_raw = item.cash_amount
            iid: int | None = item.instrument_id
            sym: str | None = None
            is_synth = bool(item.is_synthetic)
            src: Any = item.source
        else:
            raw_t = item.get("action_type")
            act_type = raw_t if isinstance(raw_t, CorporateActionType) else CorporateActionType(str(raw_t).upper())
            ex_d = _coerce_date_strict(item.get("ex_date"), "ex_date")  # type: ignore[assignment]
            rec_d = _coerce_date_strict(item.get("record_date"), "record_date", allow_none=True)
            cash_raw = item.get("cash_amount")
            iid_raw = item.get("instrument_id")
            iid = int(iid_raw) if iid_raw is not None else None
            sym_raw = item.get("symbol")
            sym = str(sym_raw) if sym_raw is not None else None
            is_synth = bool(item.get("is_synthetic", False))
            src = item.get("source")

        if act_type != CorporateActionType.DIVIDEND:
            continue
        cash_d = _coerce_decimal_strict(cash_raw, "cash_amount", quantum=_CASH_DEC_4)
        assert cash_d is not None and cash_d > 0

        if fixed_shares is not None:
            eligible_shares = fixed_shares
        else:
            eligible_dates = [d for d in dated_holdings if d < ex_d]
            if not eligible_dates:
                eligible_shares = 0
            else:
                latest_prior = max(eligible_dates)
                eligible_shares = max(0, int(dated_holdings[latest_prior]))

        if eligible_shares <= 0:
            continue

        credit_date = rec_d if (credit_on_record_date and rec_d is not None) else ex_d
        total_cash = (Decimal(eligible_shares) * cash_d).quantize(_PAISE_Q, rounding=ROUND_HALF_UP)
        credits.append(
            DividendCashCredit(
                instrument_id=int(iid) if iid is not None else None,
                symbol=str(sym) if sym else None,
                ex_date=ex_d,
                credit_date=credit_date,
                eligible_shares=eligible_shares,
                dividend_per_share=cash_d,
                cash_credit_inr=total_cash,
                is_synthetic=is_synth,
                source=str(src) if src else None,
            )
        )
    credits.sort(key=lambda c: (c.ex_date, c.credit_date))
    return credits


def _resolve_instrument_id(session: Session, raw: dict[str, Any]) -> int:
    if raw.get("instrument_id") is not None:
        iid = int(raw["instrument_id"])
        if session.get(Instrument, iid) is None:
            raise ValueError(f"Unknown instrument_id={iid}")
        return iid
    raw_isin = raw.get("isin")
    if raw_isin:
        isin = normalize_isin(str(raw_isin))
        if isin is None:
            raise ValueError(f"Invalid ISIN {raw_isin!r}")
        inst = session.execute(select(Instrument).where(Instrument.isin == isin)).scalar_one_or_none()
        if inst is not None:
            return inst.id
    sym = str(raw.get("symbol") or "").strip().upper()
    exch_val = raw.get("exchange") or Exchange.NSE
    exch = exch_val if isinstance(exch_val, Exchange) else Exchange(str(exch_val).strip().upper())
    if sym:
        listing = session.execute(
            select(ExchangeListing).where(
                ExchangeListing.symbol == sym,
                ExchangeListing.exchange == exch,
            )
        ).scalar_one_or_none()
        if listing is not None:
            return listing.instrument_id
    raise ValueError(f"Instrument not registered for corporate action (symbol={sym!r}, isin={raw_isin!r})")


def assert_matching_provenance(
    existing: Any,
    *,
    dataset_label: str,
    identity_desc: str,
    provenance_tier: str,
    is_official_feed: bool,
    is_synthetic: bool,
) -> None:
    """Raise an explicit ValueError when an existing row's provenance conflicts with incoming data."""
    if (
        bool(getattr(existing, "is_synthetic", False)) == bool(is_synthetic)
        and bool(getattr(existing, "is_official_feed", False)) == bool(is_official_feed)
        and str(getattr(existing, "provenance_tier", "")) == provenance_tier
    ):
        return
    raise ValueError(
        f"Provenance conflict for {dataset_label} ({identity_desc}): "
        f"existing(tier={getattr(existing, 'provenance_tier', None)!r}, "
        f"is_synthetic={bool(getattr(existing, 'is_synthetic', False))}, "
        f"is_official_feed={bool(getattr(existing, 'is_official_feed', False))}) vs "
        f"incoming(tier={provenance_tier!r}, "
        f"is_synthetic={bool(is_synthetic)}, "
        f"is_official_feed={bool(is_official_feed)})"
    )


def _same_action_fields(existing: CorporateAction, cleaned: dict[str, Any]) -> bool:
    return bool(
        existing.record_date == cleaned["record_date"]
        and existing.ratio_numerator == cleaned["ratio_numerator"]
        and existing.ratio_denominator == cleaned["ratio_denominator"]
        and existing.cash_amount == cleaned["cash_amount"]
        and (existing.notes or None) == cleaned["notes"]
    )


def _same_action_payload(
    existing: CorporateAction,
    cleaned: dict[str, Any],
    *,
    provenance_tier: str | None = None,
    is_official_feed: bool | None = None,
    is_synthetic: bool | None = None,
) -> bool:
    if not _same_action_fields(existing, cleaned):
        return False
    if provenance_tier is not None and str(existing.provenance_tier) != provenance_tier:
        return False
    if is_official_feed is not None and bool(existing.is_official_feed) != bool(is_official_feed):
        return False
    if is_synthetic is not None and bool(existing.is_synthetic) != bool(is_synthetic):
        return False
    return True


def ingest_corporate_actions(
    session: Session,
    records: Sequence[dict[str, Any]],
    *,
    source: str = "local_csv_unverified",
    retrieved_at: datetime | None = None,
    is_official_feed: bool = False,
    is_synthetic: bool = False,
    provenance_tier: str | None = None,
    fail_on_error: bool = True,
) -> dict[str, Any]:
    """Validate and atomically ingest corporate actions into PostgreSQL `corporate_actions`."""
    clean_source = source.strip()
    if not clean_source:
        raise ValueError("source must be non-empty")
    ret_at = _coerce_utc(retrieved_at)
    tier, official_flag, synth_flag = resolve_provenance_flags(
        is_synthetic=is_synthetic,
        is_official_feed=is_official_feed,
        provenance_tier=provenance_tier,
    )

    validation = validate_corporate_actions(records)
    if fail_on_error and not validation.valid:
        raise ValueError("; ".join(validation.errors))

    inserted = 0
    skipped = 0
    rejected: list[str] = list(validation.errors)

    for idx, cleaned in enumerate(validation.valid_records, start=1):
        try:
            iid = _resolve_instrument_id(session, cleaned)
            existing = session.execute(
                select(CorporateAction).where(
                    CorporateAction.instrument_id == iid,
                    CorporateAction.action_type == cleaned["action_type"],
                    CorporateAction.ex_date == cleaned["ex_date"],
                )
            ).scalar_one_or_none()

            if existing is not None:
                if _same_action_fields(existing, cleaned):
                    assert_matching_provenance(
                        existing,
                        dataset_label=cleaned["action_type"].value,
                        identity_desc=f"instrument_id={iid}, ex_date={cleaned['ex_date']}",
                        provenance_tier=tier,
                        is_official_feed=official_flag,
                        is_synthetic=synth_flag,
                    )
                    skipped += 1
                    continue
                raise ValueError(
                    f"Conflicting {cleaned['action_type'].value} already stored for instrument_id={iid} "
                    f"on ex_date={cleaned['ex_date']}"
                )

            session.add(
                CorporateAction(
                    instrument_id=iid,
                    action_type=cleaned["action_type"],
                    ex_date=cleaned["ex_date"],
                    record_date=cleaned["record_date"],
                    ratio_numerator=cleaned["ratio_numerator"],
                    ratio_denominator=cleaned["ratio_denominator"],
                    cash_amount=cleaned["cash_amount"],
                    notes=cleaned["notes"],
                    source=clean_source,
                    provenance_tier=tier,
                    is_official_feed=official_flag,
                    is_synthetic=synth_flag,
                    retrieved_at=ret_at,
                )
            )
            session.flush()
            inserted += 1
        except ValueError as exc:
            if fail_on_error:
                raise
            rejected.append(f"Record {idx}: {exc}")

    return {"inserted": inserted, "skipped": skipped, "rejected": rejected}
