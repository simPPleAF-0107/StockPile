"""
StockPile — Deterministic Local CSV Schemas & Parsers (Stages 1.1 & 1.2)

Parses historical universe, index constituent membership `[effective_from, effective_to)`,
equity OHLCV, index OHLCV, corporate actions, market capitalization history, and
revision-aware point-in-time fundamentals CSV payloads without external HTTP calls.
Never classifies local CSV uploads as official exchange feeds by default.
"""
from __future__ import annotations

import csv
import hashlib
import math
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from io import StringIO
from typing import Any

from backend.app.data.ingestion.instrument_loader import normalize_isin
from backend.app.data.normalization.corporate_actions import _validate_single_action
from backend.app.database.models.instrument import Exchange, ListingStatus, MarketCapCategory
from backend.app.database.models.market_data import CorporateActionType

_DEC_6 = Decimal("0.000001")
_DEC_4 = Decimal("0.0001")
_DEC_2 = Decimal("0.01")


class CSVSchemaError(ValueError):
    """Raised when a CSV payload is empty or missing required schema headers."""


@dataclass
class CSVParsedResult:
    dataset_type: str
    content_sha256: str
    rows_total: int
    valid_rows: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def compute_csv_sha256(csv_text: str) -> str:
    """Compute canonical SHA-256 over BOM-stripped normalized line endings without extra state."""
    normalized = csv_text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _read_csv_rows(csv_text: str, required_cols: set[str], dataset_type: str) -> tuple[list[dict[str, str]], str]:
    if not csv_text or not csv_text.strip():
        raise CSVSchemaError(f"{dataset_type} CSV payload is empty")
    reader = csv.DictReader(StringIO(csv_text.lstrip("\ufeff")))
    if not reader.fieldnames:
        raise CSVSchemaError(f"{dataset_type} CSV has no header row")

    normalized_headers = {str(h).strip().lower() for h in reader.fieldnames if h is not None}
    missing = required_cols - normalized_headers
    if missing:
        raise CSVSchemaError(
            f"{dataset_type} CSV missing required column(s): {sorted(missing)}"
        )

    rows: list[dict[str, str]] = []
    for raw in reader:
        cleaned = {
            str(k).strip().lower(): (v.strip() if isinstance(v, str) else "")
            for k, v in raw.items()
            if k is not None
        }
        if not any(cleaned.values()):
            continue
        rows.append(cleaned)

    if not rows:
        raise CSVSchemaError(f"{dataset_type} CSV contains zero data rows")
    return rows, compute_csv_sha256(csv_text)


def _parse_date_strict(raw: str | None, field_name: str, *, allow_none: bool = False) -> date | None:
    text = (raw or "").strip()
    if not text:
        if allow_none:
            return None
        raise ValueError(f"missing required date field '{field_name}'")
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"invalid date in '{field_name}': {text!r}")


def _parse_timestamp_utc_strict(
    raw: str | None, field_name: str, *, allow_none: bool = False
) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        if allow_none:
            return None
        raise ValueError(f"missing required timestamp '{field_name}'")
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"invalid ISO timestamp in '{field_name}': {text!r}") from exc
    if dt.tzinfo is None:
        raise ValueError(f"timestamp '{field_name}' must include explicit timezone offset")
    return dt


def _parse_decimal_strict(
    raw: str | None,
    field_name: str,
    *,
    quantum: Decimal = _DEC_4,
    allow_none: bool = False,
) -> Decimal | None:
    text = (raw or "").strip()
    if not text:
        if allow_none:
            return None
        raise ValueError(f"missing required numeric field '{field_name}'")
    lowered = text.lower()
    if lowered in {"true", "false", "nan", "inf", "+inf", "-inf", "infinity", "-infinity"}:
        raise ValueError(f"non-finite or boolean value in '{field_name}': {text!r}")
    try:
        dec = Decimal(text)
        if not dec.is_finite() or not math.isfinite(float(dec)):
            raise ValueError(f"non-finite value in '{field_name}': {text!r}")
        return dec.quantize(quantum, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValueError(f"invalid or out-of-precision numeric value in '{field_name}': {text!r}") from exc


def _parse_int_strict(raw: str | None, field_name: str, *, allow_none: bool = False) -> int | None:
    text = (raw or "").strip()
    if not text:
        if allow_none:
            return None
        raise ValueError(f"missing required integer field '{field_name}'")
    if text.lower() in {"true", "false"}:
        raise ValueError(f"boolean value not permitted in integer field '{field_name}'")
    try:
        dec = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"invalid integer in '{field_name}': {text!r}") from exc
    if not dec.is_finite() or dec != dec.to_integral_value():
        raise ValueError(f"non-integer value in '{field_name}': {text!r}")
    return int(dec)


def _parse_bool_strict(raw: str | None, field_name: str, *, default: bool = False) -> bool:
    text = (raw or "").strip().lower()
    if not text:
        return default
    if text in {"true", "1", "yes", "y"}:
        return True
    if text in {"false", "0", "no", "n"}:
        return False
    raise ValueError(f"invalid boolean value in '{field_name}': {raw!r}")


def parse_universe_csv(csv_text: str) -> CSVParsedResult:
    """Parse historical instrument universe CSV with listing status and lifecycle dates."""
    rows, digest = _read_csv_rows(csv_text, {"symbol", "isin"}, "instruments")
    parsed = CSVParsedResult(dataset_type="instruments", content_sha256=digest, rows_total=len(rows))

    for idx, row in enumerate(rows, start=1):
        try:
            symbol = row.get("symbol", "").strip().upper()
            if not symbol:
                raise ValueError("empty symbol")
            isin = normalize_isin(row.get("isin"))
            if isin is None:
                raise ValueError(f"invalid ISIN {row.get('isin')!r}")
            exch = Exchange((row.get("exchange") or "NSE").strip().upper())
            status_raw = (row.get("listing_status") or "ACTIVE").strip().upper()
            listing_status = ListingStatus(status_raw)
            listed_date = _parse_date_strict(row.get("listed_date"), "listed_date", allow_none=True)
            delisted_date = _parse_date_strict(
                row.get("delisted_date"), "delisted_date", allow_none=True
            )
            if listed_date is not None and delisted_date is not None and delisted_date < listed_date:
                raise ValueError(
                    f"delisted_date ({delisted_date}) precedes listed_date ({listed_date})"
                )
            mcap_raw = (row.get("market_cap_category") or "").strip().upper()
            mcap = MarketCapCategory(mcap_raw) if mcap_raw else None
            active_default = listing_status in {ListingStatus.ACTIVE, ListingStatus.SUSPENDED}
            active = _parse_bool_strict(row.get("active"), "active", default=active_default)

            parsed.valid_rows.append(
                {
                    "symbol": symbol,
                    "exchange": exch,
                    "isin": isin,
                    "company_name": row.get("company_name") or symbol,
                    "sector": row.get("sector") or None,
                    "industry": row.get("industry") or None,
                    "segment": (row.get("segment") or "EQ").upper(),
                    "listing_status": listing_status,
                    "listed_date": listed_date,
                    "delisted_date": delisted_date,
                    "market_cap_category": mcap,
                    "active": active,
                }
            )
        except ValueError as exc:
            parsed.errors.append(f"Row {idx}: {exc}")

    return parsed


def parse_index_constituents_csv(csv_text: str) -> CSVParsedResult:
    """Parse index membership `[effective_from, effective_to)` intervals with exact Decimal weights."""
    rows, digest = _read_csv_rows(
        csv_text,
        {"index_name", "effective_from"},
        "index_constituents",
    )
    parsed = CSVParsedResult(
        dataset_type="index_constituents", content_sha256=digest, rows_total=len(rows)
    )

    for idx, row in enumerate(rows, start=1):
        try:
            index_name = row.get("index_name", "").strip().upper()
            if not index_name:
                raise ValueError("empty index_name")
            symbol = row.get("symbol", "").strip().upper() or None
            raw_isin = row.get("isin", "").strip()
            isin = normalize_isin(raw_isin) if raw_isin else None
            if raw_isin and isin is None:
                raise ValueError(f"invalid ISIN {raw_isin!r}")
            if not isin and not symbol:
                raise ValueError("row requires either valid 'isin' or 'symbol'")

            exch_str = (row.get("exchange") or "NSE").strip().upper()
            exchange = Exchange(exch_str)
            eff_from = _parse_date_strict(row.get("effective_from"), "effective_from")
            eff_to = _parse_date_strict(row.get("effective_to"), "effective_to", allow_none=True)
            assert eff_from is not None
            if eff_to is not None and eff_to <= eff_from:
                raise ValueError(
                    f"half-open interval [{eff_from}, {eff_to}) requires effective_to > effective_from"
                )
            weight = _parse_decimal_strict(
                row.get("weight"), "weight", quantum=_DEC_4, allow_none=True
            )
            if weight is not None and (weight < Decimal("0") or weight > Decimal("100")):
                raise ValueError(f"weight={weight} outside [0, 100]")

            parsed.valid_rows.append(
                {
                    "index_name": index_name,
                    "symbol": symbol,
                    "exchange": exchange,
                    "isin": isin,
                    "effective_from": eff_from,
                    "effective_to": eff_to,
                    "weight": weight,
                }
            )
        except ValueError as exc:
            parsed.errors.append(f"Row {idx}: {exc}")

    return parsed


def parse_ohlcv_csv(csv_text: str) -> CSVParsedResult:
    """Parse raw unadjusted equity OHLCV CSV rows into exact Decimal / integer values."""
    rows, digest = _read_csv_rows(
        csv_text,
        {"date", "open", "high", "low", "close", "volume"},
        "market_prices",
    )
    parsed = CSVParsedResult(
        dataset_type="market_prices", content_sha256=digest, rows_total=len(rows)
    )

    for idx, row in enumerate(rows, start=1):
        try:
            dt = _parse_date_strict(row.get("date"), "date")
            open_p = _parse_decimal_strict(row.get("open"), "open", quantum=_DEC_4)
            high_p = _parse_decimal_strict(row.get("high"), "high", quantum=_DEC_4)
            low_p = _parse_decimal_strict(row.get("low"), "low", quantum=_DEC_4)
            close_p = _parse_decimal_strict(row.get("close"), "close", quantum=_DEC_4)
            vol = _parse_int_strict(row.get("volume"), "volume")
            assert dt is not None and open_p is not None and high_p is not None
            assert low_p is not None and close_p is not None and vol is not None

            if min(open_p, high_p, low_p, close_p) <= Decimal("0"):
                raise ValueError("OHLC prices must be strictly positive")
            if high_p < max(open_p, close_p) or low_p > min(open_p, close_p) or high_p < low_p:
                raise ValueError("OHLC envelope violated (require low <= open,close <= high)")
            if vol < 0:
                raise ValueError("volume cannot be negative")

            adj_p = _parse_decimal_strict(
                row.get("adjusted_close"), "adjusted_close", quantum=_DEC_4, allow_none=True
            )
            turnover = _parse_decimal_strict(
                row.get("turnover_inr"), "turnover_inr", quantum=_DEC_2, allow_none=True
            )
            if turnover is not None and turnover < Decimal("0"):
                raise ValueError("turnover_inr cannot be negative")
            deliv = _parse_decimal_strict(
                row.get("deliverable_pct"), "deliverable_pct", quantum=_DEC_2, allow_none=True
            )
            if deliv is not None and (deliv < Decimal("0") or deliv > Decimal("100")):
                raise ValueError("deliverable_pct outside [0, 100]")

            upper_c = _parse_decimal_strict(
                row.get("upper_circuit"), "upper_circuit", quantum=_DEC_4, allow_none=True
            )
            lower_c = _parse_decimal_strict(
                row.get("lower_circuit"), "lower_circuit", quantum=_DEC_4, allow_none=True
            )
            if upper_c is not None and upper_c <= Decimal("0"):
                raise ValueError("upper_circuit must be positive")
            if lower_c is not None and lower_c <= Decimal("0"):
                raise ValueError("lower_circuit must be positive")
            if upper_c is not None and lower_c is not None and upper_c < lower_c:
                raise ValueError("upper_circuit cannot be below lower_circuit")

            suspended = _parse_bool_strict(row.get("is_suspended"), "is_suspended", default=False)

            parsed.valid_rows.append(
                {
                    "date": dt,
                    "open": open_p,
                    "high": high_p,
                    "low": low_p,
                    "close": close_p,
                    "volume": vol,
                    "adjusted_close": adj_p,
                    "turnover_inr": turnover,
                    "deliverable_pct": deliv,
                    "upper_circuit": upper_c,
                    "lower_circuit": lower_c,
                    "is_suspended": suspended,
                }
            )
        except ValueError as exc:
            parsed.errors.append(f"Row {idx}: {exc}")

    return parsed


def parse_index_ohlcv_csv(csv_text: str) -> CSVParsedResult:
    """Parse index OHLCV CSV rows (nullable volume preserved)."""
    rows, digest = _read_csv_rows(
        csv_text,
        {"index_name", "date", "open", "high", "low", "close"},
        "market_indices",
    )
    parsed = CSVParsedResult(
        dataset_type="market_indices", content_sha256=digest, rows_total=len(rows)
    )

    for idx, row in enumerate(rows, start=1):
        try:
            index_name = row.get("index_name", "").strip().upper()
            if not index_name:
                raise ValueError("empty index_name")
            dt = _parse_date_strict(row.get("date"), "date")
            open_p = _parse_decimal_strict(row.get("open"), "open", quantum=_DEC_4)
            high_p = _parse_decimal_strict(row.get("high"), "high", quantum=_DEC_4)
            low_p = _parse_decimal_strict(row.get("low"), "low", quantum=_DEC_4)
            close_p = _parse_decimal_strict(row.get("close"), "close", quantum=_DEC_4)
            vol = _parse_int_strict(row.get("volume"), "volume", allow_none=True)
            assert open_p is not None and high_p is not None and low_p is not None and close_p is not None

            if min(open_p, high_p, low_p, close_p) <= Decimal("0"):
                raise ValueError("index OHLC values must be positive")
            if high_p < max(open_p, close_p) or low_p > min(open_p, close_p) or high_p < low_p:
                raise ValueError("index OHLC envelope violated")
            if vol is not None and vol < 0:
                raise ValueError("index volume cannot be negative")

            parsed.valid_rows.append(
                {
                    "index_name": index_name,
                    "date": dt,
                    "open": open_p,
                    "high": high_p,
                    "low": low_p,
                    "close": close_p,
                    "volume": vol,
                }
            )
        except ValueError as exc:
            parsed.errors.append(f"Row {idx}: {exc}")

    return parsed


def parse_corporate_actions_csv(csv_text: str) -> CSVParsedResult:
    """Parse corporate actions CSV rows without inferring missing ratios or cash amounts."""
    rows, digest = _read_csv_rows(
        csv_text,
        {"action_type", "ex_date"},
        "corporate_actions",
    )
    parsed = CSVParsedResult(
        dataset_type="corporate_actions", content_sha256=digest, rows_total=len(rows)
    )
    seen: set[tuple[Any, CorporateActionType, date]] = set()

    for idx, row in enumerate(rows, start=1):
        try:
            act_raw = row.get("action_type", "").strip().upper()
            act_type = CorporateActionType(act_raw)
            ex_d = _parse_date_strict(row.get("ex_date"), "ex_date")
            rec_d = _parse_date_strict(row.get("record_date"), "record_date", allow_none=True)
            num = _parse_decimal_strict(
                row.get("ratio_numerator"), "ratio_numerator", quantum=_DEC_6, allow_none=True
            )
            den = _parse_decimal_strict(
                row.get("ratio_denominator"), "ratio_denominator", quantum=_DEC_6, allow_none=True
            )
            cash = _parse_decimal_strict(
                row.get("cash_amount"), "cash_amount", quantum=_DEC_4, allow_none=True
            )
            raw_isin = row.get("isin", "").strip()
            isin = normalize_isin(raw_isin) if raw_isin else None
            if raw_isin and isin is None:
                raise ValueError(f"invalid ISIN {raw_isin!r}")
            exch = Exchange((row.get("exchange") or "NSE").strip().upper())
            sym = row.get("symbol", "").strip().upper() or None
            validated = _validate_single_action(
                {
                    "symbol": sym,
                    "exchange": exch,
                    "isin": isin,
                    "action_type": act_type,
                    "ex_date": ex_d,
                    "record_date": rec_d,
                    "ratio_numerator": num,
                    "ratio_denominator": den,
                    "cash_amount": cash,
                    "notes": row.get("notes") or None,
                }
            )
            if validated["isin"] is not None:
                ident: Any = ("isin", validated["isin"])
            elif validated["symbol"] is not None:
                ident = ("sym", validated["symbol"], exch.value)
            else:
                ident = ("default", "")
            dedup_key = (ident, validated["action_type"], validated["ex_date"])
            if dedup_key in seen:
                raise ValueError(
                    f"duplicate/conflicting {validated['action_type'].value} "
                    f"on ex_date={validated['ex_date']}"
                )
            seen.add(dedup_key)
            parsed.valid_rows.append(validated)
        except ValueError as exc:
            parsed.errors.append(f"Row {idx}: {exc}")

    return parsed


def parse_market_cap_csv(csv_text: str) -> CSVParsedResult:
    """Parse historical `shares_outstanding` & `market_cap_inr` CSV rows."""
    rows, digest = _read_csv_rows(
        csv_text,
        {"trading_date", "shares_outstanding"},
        "market_cap_history",
    )
    parsed = CSVParsedResult(
        dataset_type="market_cap_history", content_sha256=digest, rows_total=len(rows)
    )

    seen_dates: set[date] = set()
    for idx, row in enumerate(rows, start=1):
        try:
            td = _parse_date_strict(row.get("trading_date"), "trading_date")
            assert td is not None
            if td in seen_dates:
                raise ValueError(f"duplicate trading_date={td.isoformat()}")
            seen_dates.add(td)
            shares = _parse_int_strict(row.get("shares_outstanding"), "shares_outstanding")
            assert shares is not None
            if shares <= 0:
                raise ValueError("shares_outstanding must be strictly positive")
            mcap = _parse_decimal_strict(
                row.get("market_cap_inr"), "market_cap_inr", quantum=_DEC_2, allow_none=True
            )
            close_p = _parse_decimal_strict(
                row.get("close_price") or row.get("close"),
                "close_price",
                quantum=_DEC_4,
                allow_none=True,
            )
            if mcap is not None and mcap <= Decimal("0"):
                raise ValueError("market_cap_inr must be strictly positive")
            if close_p is not None and close_p <= Decimal("0"):
                raise ValueError("close_price must be strictly positive")
            if mcap is None and close_p is None:
                raise ValueError("either market_cap_inr or same-date close_price is required")
            parsed.valid_rows.append(
                {
                    "trading_date": td,
                    "shares_outstanding": shares,
                    "market_cap_inr": mcap,
                    "close_price": close_p,
                }
            )
        except ValueError as exc:
            parsed.errors.append(f"Row {idx}: {exc}")

    return parsed


def parse_fundamentals_csv(
    csv_text: str,
    *,
    allow_missing_published_at: bool = False,
) -> CSVParsedResult:
    """Parse revision-aware point-in-time fundamental CSV rows without overwriting semantics."""
    rows, digest = _read_csv_rows(
        csv_text,
        {"fiscal_year", "period_end_date"},
        "fundamentals",
    )
    parsed = CSVParsedResult(
        dataset_type="fundamentals", content_sha256=digest, rows_total=len(rows)
    )

    dec_2_cols = (
        "revenue",
        "gross_profit",
        "operating_profit",
        "net_profit",
        "total_assets",
        "current_assets",
        "current_liabilities",
        "long_term_debt",
        "total_liabilities",
        "retained_earnings",
        "operating_cash_flow",
        "free_cash_flow",
        "promoter_holding_pct",
        "promoter_pledge_pct",
        "shares_outstanding",
    )
    dec_4_cols = (
        "eps",
        "book_value",
        "roe",
        "roce",
        "debt_to_equity",
        "operating_margin",
        "dividend_yield",
        "pe_ratio",
        "pb_ratio",
        "ev_ebitda",
        "current_ratio",
        "interest_coverage",
    )

    for idx, row in enumerate(rows, start=1):
        try:
            fy = _parse_int_strict(row.get("fiscal_year"), "fiscal_year")
            fq = _parse_int_strict(row.get("fiscal_quarter"), "fiscal_quarter", allow_none=True)
            if fq is not None and fq not in (1, 2, 3, 4):
                raise ValueError(f"fiscal_quarter must be 1..4 (got {fq})")
            rev = _parse_int_strict(row.get("filing_revision") or "1", "filing_revision")
            assert fy is not None and rev is not None
            if rev < 1:
                raise ValueError("filing_revision must be >= 1")
            is_consol = _parse_bool_strict(row.get("is_consolidated"), "is_consolidated", default=True)
            is_restated = _parse_bool_strict(row.get("is_restated"), "is_restated", default=(rev > 1))
            if rev == 1 and is_restated:
                raise ValueError("filing_revision=1 cannot have is_restated=True")

            pe_date = _parse_date_strict(row.get("period_end_date"), "period_end_date")
            pub_dt = _parse_timestamp_utc_strict(
                row.get("published_at"), "published_at", allow_none=allow_missing_published_at
            )

            item: dict[str, Any] = {
                "fiscal_year": fy,
                "fiscal_quarter": fq,
                "filing_revision": rev,
                "is_consolidated": is_consol,
                "is_restated": is_restated,
                "period_end_date": pe_date,
                "published_at": pub_dt,
            }
            for col in dec_2_cols:
                item[col] = _parse_decimal_strict(row.get(col), col, quantum=_DEC_2, allow_none=True)
            for col in dec_4_cols:
                item[col] = _parse_decimal_strict(row.get(col), col, quantum=_DEC_4, allow_none=True)
            parsed.valid_rows.append(item)
        except ValueError as exc:
            parsed.errors.append(f"Row {idx}: {exc}")

    return parsed
