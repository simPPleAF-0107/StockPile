"""
StockPile — Backward Point-in-Time OHLCV Normalization Engine (Stage 1.2)

Applies strictly causal cumulative backward price and inverse volume adjustments:
For evaluation date `t` and corporate action `a` with `ex_date` `e`:

    historical_date < e <= t

    F_t(tau) = prod_{tau < e <= t} (1 / R_a)    where R_a = numerator / denominator

Never mutates stored raw OHLCV records and never folds future corporate actions
(`e > t`) into historical prices. Supports explicit separation between
`split_bonus_only` (default) and `total_return` (with cash-dividend factor).
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal, overload

import pandas as pd

from backend.app.data.normalization.corporate_actions import (
    _coerce_date_strict,
    _coerce_decimal_strict,
    compute_action_ratio,
    validate_corporate_actions,
)
from backend.app.database.models.instrument import Exchange
from backend.app.database.models.market_data import CorporateAction, CorporateActionType

NORMALIZATION_METHODOLOGY_VERSION = "ca-adjuster-v1.0"
_PX_DEC_4 = Decimal("0.0001")
_TURN_DEC_2 = Decimal("0.01")
_FACTOR_Q = Decimal("0.00000001")
_EXTRA_ADJ_COLS = (
    "raw_open",
    "raw_high",
    "raw_low",
    "raw_close",
    "raw_volume",
    "split_bonus_factor",
    "dividend_factor",
    "adjustment_factor",
    "adjusted_turnover_inr",
    "price_series_type",
    "evaluation_date",
    "methodology_version",
    "is_synthetic",
)


def _with_empty_adjusted_schema(df: pd.DataFrame) -> pd.DataFrame:
    out = df.drop(columns=["_bar_date"], errors="ignore").copy()
    for col in _EXTRA_ADJ_COLS:
        if col not in out.columns:
            out[col] = pd.Series(dtype="object")
    return out


@dataclass(frozen=True)
class AdjustmentMetadata:
    """Audit metadata describing point-in-time OHLCV normalization boundaries."""

    evaluation_date: date
    mode: Literal["split_bonus_only", "total_return"]
    methodology_version: str
    actions_applied_count: int
    actions_ignored_future_count: int
    applied_actions: list[dict[str, Any]] = field(default_factory=list)
    is_synthetic: bool = False
    sources: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _df_cell_clean(val: Any) -> Any:
    """Convert pandas empty float NaN/NaT to None while keeping Inf corrupt for strict validation."""
    if val is None:
        return None
    if isinstance(val, float):
        if pd.isna(val):
            return None
        return val
    if isinstance(val, pd.Timestamp):
        if pd.isna(val):
            return None
        return val.date()
    return val


def _norm_optional_str(val: Any) -> str | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if isinstance(val, Exchange):
        return val.value.upper()
    text = str(val).strip().upper()
    return text or None


def _norm_optional_int(val: Any, field_name: str) -> int | None:
    dec = _coerce_decimal_strict(val, field_name, allow_none=True)
    if dec is None:
        return None
    if dec != dec.to_integral_value() or dec <= 0:
        raise ValueError(f"'{field_name}' must be a positive integer, got {val!r}")
    return int(dec)


def _extract_single_instrument_identity(
    rows: Sequence[dict[str, Any]],
    *,
    label: str,
) -> dict[str, Any]:
    """Ensure every row referencing instrument identifiers targets the same single instrument."""
    identity: dict[str, Any] = {
        "instrument_id": None,
        "isin": None,
        "symbol": None,
        "exchange": None,
    }
    if not rows:
        return identity

    for field_name in ("instrument_id", "isin", "symbol", "exchange"):
        present: set[Any] = set()
        has_present = False
        has_missing = False
        for row in rows:
            raw_val = row.get(field_name)
            norm_val = (
                _norm_optional_int(raw_val, field_name)
                if field_name == "instrument_id"
                else _norm_optional_str(raw_val)
            )
            if norm_val is None:
                has_missing = True
            else:
                has_present = True
                present.add(norm_val)
        if len(present) > 1:
            raise ValueError(
                f"Mixed {field_name} values in {label} for single-instrument adjustment: "
                f"{sorted(str(v) for v in present)}"
            )
        if has_present and has_missing:
            raise ValueError(
                f"Inconsistent {label}: '{field_name}' is specified on some rows and missing on others"
            )
        if present:
            identity[field_name] = next(iter(present))
    return identity


def _extract_prices_identity(prices_df: pd.DataFrame) -> dict[str, Any]:
    id_cols = [c for c in ("instrument_id", "isin", "symbol", "exchange") if c in prices_df.columns]
    if not id_cols or prices_df.empty:
        return {"instrument_id": None, "isin": None, "symbol": None, "exchange": None}
    subset = prices_df[id_cols].to_dict(orient="records")
    cleaned = [{k: _df_cell_clean(v) for k, v in row.items()} for row in subset]
    return _extract_single_instrument_identity(cleaned, label="prices_df")


def _normalize_actions_rows(
    actions_df: pd.DataFrame | Sequence[dict[str, Any] | CorporateAction] | None,
    *,
    prices_identity: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    if actions_df is None:
        return []
    is_dataframe = isinstance(actions_df, pd.DataFrame)
    if isinstance(actions_df, pd.DataFrame):
        if actions_df.empty:
            return []
        raw_items: Sequence[Any] = actions_df.to_dict(orient="records")
    else:
        raw_items = actions_df

    if not raw_items:
        return []

    cleaned_rows: list[dict[str, Any]] = []
    provenance_extras: list[tuple[str | None, bool]] = []
    for item in raw_items:
        if isinstance(item, CorporateAction):
            cleaned_rows.append(
                {
                    "instrument_id": item.instrument_id,
                    "action_type": item.action_type,
                    "ex_date": item.ex_date,
                    "record_date": item.record_date,
                    "ratio_numerator": item.ratio_numerator,
                    "ratio_denominator": item.ratio_denominator,
                    "cash_amount": item.cash_amount,
                    "notes": item.notes,
                }
            )
            provenance_extras.append(
                (str(item.source) if item.source is not None else None, bool(item.is_synthetic))
            )
            continue

        if not isinstance(item, dict):
            raise ValueError(f"Unsupported corporate action record type: {type(item).__name__}")
        cleaned_raw = (
            {k: _df_cell_clean(v) for k, v in item.items()} if is_dataframe else dict(item)
        )
        cleaned_rows.append(cleaned_raw)
        src_val = cleaned_raw.get("source")
        provenance_extras.append(
            (
                str(src_val) if src_val is not None else None,
                bool(cleaned_raw.get("is_synthetic") or False),
            )
        )

    # 1) Reject mixed-instrument / mixed-symbol corporate-action batches up front
    actions_identity = _extract_single_instrument_identity(cleaned_rows, label="actions_df")
    if prices_identity is not None:
        for field_name in ("instrument_id", "isin", "symbol", "exchange"):
            a_val = actions_identity.get(field_name)
            p_val = prices_identity.get(field_name)
            if a_val is not None and p_val is not None and a_val != p_val:
                raise ValueError(
                    f"Corporate-action {field_name}={a_val!r} does not match "
                    f"prices_df {field_name}={p_val!r}"
                )

    # 2) Validate all records and reject duplicate or conflicting (action_type, ex_date)
    validation = validate_corporate_actions(cleaned_rows)
    if not validation.valid:
        raise ValueError("; ".join(validation.errors))

    out: list[dict[str, Any]] = []
    seen_type_date: dict[tuple[CorporateActionType, date], dict[str, Any]] = {}
    for validated, (src_val, synth_val) in zip(validation.valid_records, provenance_extras, strict=True):
        key = (validated["action_type"], validated["ex_date"])
        if key in seen_type_date:
            raise ValueError(
                f"Duplicate/conflicting corporate action {validated['action_type'].value} "
                f"on ex_date={validated['ex_date']}"
            )
        seen_type_date[key] = validated
        out.append(
            {
                **validated,
                "source": src_val,
                "is_synthetic": synth_val,
            }
        )

    out.sort(key=lambda a: (a["ex_date"], a["action_type"].value))
    return out


def _extract_bar_date(val: Any) -> date:
    if isinstance(val, pd.Timestamp):
        if pd.isna(val):
            raise ValueError("NaT date value in prices_df")
        dt_part = val.date()
        assert isinstance(dt_part, date)
        return dt_part
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    return _coerce_date_strict(val, "date")  # type: ignore[return-value]


@overload
def adjust_ohlcv_as_of(
    prices_df: pd.DataFrame,
    actions_df: pd.DataFrame | Sequence[dict[str, Any] | CorporateAction] | None = None,
    evaluation_date: date | None = None,
    *,
    mode: Literal["split_bonus_only", "total_return"] = "split_bonus_only",
    return_metadata: Literal[False] = False,
) -> pd.DataFrame: ...


@overload
def adjust_ohlcv_as_of(
    prices_df: pd.DataFrame,
    actions_df: pd.DataFrame | Sequence[dict[str, Any] | CorporateAction] | None = None,
    evaluation_date: date | None = None,
    *,
    mode: Literal["split_bonus_only", "total_return"] = "split_bonus_only",
    return_metadata: Literal[True],
) -> tuple[pd.DataFrame, AdjustmentMetadata]: ...


def adjust_ohlcv_as_of(
    prices_df: pd.DataFrame,
    actions_df: pd.DataFrame | Sequence[dict[str, Any] | CorporateAction] | None = None,
    evaluation_date: date | None = None,
    *,
    mode: Literal["split_bonus_only", "total_return"] = "split_bonus_only",
    return_metadata: bool = False,
) -> pd.DataFrame | tuple[pd.DataFrame, AdjustmentMetadata]:
    """Return a backward corporate-action-adjusted copy of OHLCV as of `evaluation_date`.

    Never mutates caller inputs. Preserves `raw_open`, `raw_high`, `raw_low`, `raw_close`,
    and `raw_volume` side-by-side alongside adjusted `open`, `high`, `low`, `close`,
    `volume`, `adjustment_factor`, `price_series_type`, and provenance fields.
    """
    if mode not in ("split_bonus_only", "total_return"):
        raise ValueError(f"Unsupported price adjustment mode={mode!r}")

    required_cols = {"date", "open", "high", "low", "close", "volume"}
    missing = required_cols - set(prices_df.columns)
    if missing:
        raise ValueError(f"prices_df missing required column(s): {sorted(missing)}")

    prices_identity = _extract_prices_identity(prices_df)
    parsed_actions = _normalize_actions_rows(actions_df, prices_identity=prices_identity)

    work = prices_df.copy(deep=True)
    if work.empty:
        eval_d = evaluation_date or date.today()
        empty_warnings = ["Input prices_df is empty"]
        meta = AdjustmentMetadata(
            evaluation_date=eval_d,
            mode=mode,
            methodology_version=NORMALIZATION_METHODOLOGY_VERSION,
            actions_applied_count=0,
            actions_ignored_future_count=0,
            is_synthetic=False,
            warnings=empty_warnings,
        )
        out_empty = _with_empty_adjusted_schema(work)
        return (out_empty, meta) if return_metadata else out_empty

    work["_bar_date"] = [_extract_bar_date(v) for v in work["date"]]
    work = work.sort_values("_bar_date", kind="mergesort").reset_index(drop=True)

    warnings: list[str] = []
    if evaluation_date is None:
        eval_d = work["_bar_date"].max()
        warnings.append(
            f"evaluation_date omitted; defaulted to latest input trading date {eval_d.isoformat()}"
        )
    else:
        if isinstance(evaluation_date, datetime):
            raise ValueError("evaluation_date must be a calendar date, not datetime")
        eval_d = evaluation_date

    # Enforce strict point-in-time price boundary: drop bars > evaluation_date
    future_bars_mask = work["_bar_date"] > eval_d
    if future_bars_mask.any():
        warnings.append(
            f"Excluded {int(future_bars_mask.sum())} bar(s) after evaluation_date={eval_d.isoformat()}"
        )
        work = work.loc[~future_bars_mask].copy().reset_index(drop=True)

    eligible_actions = [a for a in parsed_actions if a["ex_date"] <= eval_d]
    future_actions = [a for a in parsed_actions if a["ex_date"] > eval_d]

    if work.empty:
        meta = AdjustmentMetadata(
            evaluation_date=eval_d,
            mode=mode,
            methodology_version=NORMALIZATION_METHODOLOGY_VERSION,
            actions_applied_count=0,
            actions_ignored_future_count=len(future_actions),
            is_synthetic=False,
            warnings=warnings,
        )
        out_empty = _with_empty_adjusted_schema(work)
        return (out_empty, meta) if return_metadata else out_empty

    # Check unsupported automated price-adjustment actions strictly on/before eval_d
    for act in eligible_actions:
        if act["action_type"] in (CorporateActionType.RIGHTS, CorporateActionType.MERGER):
            raise ValueError(
                f"{act['action_type'].value} on ex_date={act['ex_date']} cannot be auto-adjusted "
                "without explicit TERP/conversion terms (fail-closed)"
            )

    bar_dates: list[date] = work["_bar_date"].tolist()
    raw_closes: list[Decimal] = [
        _coerce_decimal_strict(v, "close")  # type: ignore[misc]
        for v in work["close"]
    ]
    raw_opens: list[Decimal] = [_coerce_decimal_strict(v, "open") for v in work["open"]]  # type: ignore[misc]
    raw_highs: list[Decimal] = [_coerce_decimal_strict(v, "high") for v in work["high"]]  # type: ignore[misc]
    raw_lows: list[Decimal] = [_coerce_decimal_strict(v, "low") for v in work["low"]]  # type: ignore[misc]
    raw_vols: list[Decimal] = [_coerce_decimal_strict(v, "volume") for v in work["volume"]]  # type: ignore[misc]

    same_day_split_dates = {
        a["ex_date"]
        for a in eligible_actions
        if a["action_type"] in (CorporateActionType.SPLIT, CorporateActionType.BONUS)
    }

    # Pre-validate dividend factors relative to pre-ex-date raw close
    div_multipliers: list[tuple[date, Decimal, dict[str, Any]]] = []
    split_multipliers: list[tuple[date, Decimal, dict[str, Any]]] = []
    symbol_changes: list[dict[str, Any]] = []

    for act in eligible_actions:
        atype = act["action_type"]
        ex_d = act["ex_date"]
        if atype in (CorporateActionType.SPLIT, CorporateActionType.BONUS):
            ratio = compute_action_ratio(act["ratio_numerator"], act["ratio_denominator"])
            px_mult = Decimal("1") / ratio
            split_multipliers.append(
                (
                    ex_d,
                    px_mult,
                    {
                        "action_type": atype.value,
                        "ex_date": ex_d.isoformat(),
                        "ratio": str(ratio.quantize(_FACTOR_Q, rounding=ROUND_HALF_UP)),
                        "price_multiplier": str(px_mult.quantize(_FACTOR_Q, rounding=ROUND_HALF_UP)),
                        "source": act.get("source"),
                        "is_synthetic": bool(act.get("is_synthetic", False)),
                    },
                )
            )
        elif atype == CorporateActionType.DIVIDEND:
            if mode == "total_return":
                cash = _coerce_decimal_strict(act["cash_amount"], "cash_amount")
                assert cash is not None and cash > 0
                prior_idx = [i for i, d in enumerate(bar_dates) if d < ex_d]
                if not prior_idx:
                    raise ValueError(
                        f"Cannot compute dividend reinvestment factor for ex_date={ex_d}: "
                        "no trading bar strictly prior to ex_date"
                    )
                prev_close = raw_closes[prior_idx[-1]]
                if cash >= prev_close:
                    raise ValueError(
                        f"Cash dividend ({cash}) equals or exceeds prior close ({prev_close}) before ex_date={ex_d}"
                    )
                if ex_d in same_day_split_dates:
                    warnings.append(
                        f"Same-day split/bonus and dividend on {ex_d.isoformat()}; "
                        "dividend ratio evaluated against pre-ex close"
                    )
                div_factor = (prev_close - cash) / prev_close
                div_multipliers.append(
                    (
                        ex_d,
                        div_factor,
                        {
                            "action_type": "DIVIDEND",
                            "ex_date": ex_d.isoformat(),
                            "cash_amount": str(cash),
                            "prior_close": str(prev_close),
                            "price_multiplier": str(
                                div_factor.quantize(_FACTOR_Q, rounding=ROUND_HALF_UP)
                            ),
                            "source": act.get("source"),
                            "is_synthetic": bool(act.get("is_synthetic", False)),
                        },
                    )
                )
        elif atype == CorporateActionType.SYMBOL_CHANGE:
            symbol_changes.append(
                {
                    "action_type": "SYMBOL_CHANGE",
                    "ex_date": ex_d.isoformat(),
                    "notes": act.get("notes"),
                    "price_multiplier": "1.00000000",
                    "source": act.get("source"),
                    "is_synthetic": bool(act.get("is_synthetic", False)),
                }
            )

    if mode == "split_bonus_only" and any(
        a["action_type"] == CorporateActionType.DIVIDEND for a in eligible_actions
    ):
        warnings.append(
            "mode='split_bonus_only' excludes cash dividends from prices; "
            "credit cash dividends separately via compute_cash_dividend_payouts"
        )

    adj_opens: list[float] = []
    adj_highs: list[float] = []
    adj_lows: list[float] = []
    adj_closes: list[float] = []
    adj_vols: list[float] = []
    split_factors_out: list[float] = []
    div_factors_out: list[float] = []
    total_factors_out: list[float] = []
    adj_turnovers_out: list[float] = []

    for i, tau in enumerate(bar_dates):
        f_split = Decimal("1")
        for ex_d, mult, _ in split_multipliers:
            if tau < ex_d <= eval_d:
                f_split *= mult

        f_div = Decimal("1")
        if mode == "total_return":
            for ex_d, mult, _ in div_multipliers:
                if tau < ex_d <= eval_d:
                    f_div *= mult

        f_total = f_split * f_div
        o_dec = (raw_opens[i] * f_total).quantize(_PX_DEC_4, rounding=ROUND_HALF_UP)
        c_dec = (raw_closes[i] * f_total).quantize(_PX_DEC_4, rounding=ROUND_HALF_UP)
        h_dec = max(o_dec, c_dec, (raw_highs[i] * f_total).quantize(_PX_DEC_4, rounding=ROUND_HALF_UP))
        l_dec = min(o_dec, c_dec, (raw_lows[i] * f_total).quantize(_PX_DEC_4, rounding=ROUND_HALF_UP))
        # Volume scales inversely strictly by share-count (split/bonus) factor
        v_dec = raw_vols[i] / f_split
        raw_turn = (raw_closes[i] * raw_vols[i]).quantize(_TURN_DEC_2, rounding=ROUND_HALF_UP)
        if f_div == Decimal("1"):
            adj_turn = ((raw_closes[i] * f_split) * v_dec).quantize(_TURN_DEC_2, rounding=ROUND_HALF_UP)
        else:
            adj_turn = raw_turn

        adj_opens.append(float(o_dec))
        adj_highs.append(float(h_dec))
        adj_lows.append(float(l_dec))
        adj_closes.append(float(c_dec))
        adj_vols.append(float(v_dec))
        split_factors_out.append(float(f_split.quantize(_FACTOR_Q, rounding=ROUND_HALF_UP)))
        div_factors_out.append(float(f_div.quantize(_FACTOR_Q, rounding=ROUND_HALF_UP)))
        total_factors_out.append(float(f_total.quantize(_FACTOR_Q, rounding=ROUND_HALF_UP)))
        adj_turnovers_out.append(float(adj_turn))

    prices_synth = bool(work["is_synthetic"].astype(bool).any()) if "is_synthetic" in work.columns else False
    applied_meta = [m for _, _, m in split_multipliers] + [m for _, _, m in div_multipliers] + symbol_changes
    actions_synth = any(bool(m.get("is_synthetic", False)) for m in applied_meta)
    combined_synth = prices_synth or actions_synth

    out = work.drop(columns=["_bar_date"]).copy()
    out["raw_open"] = [float(x) for x in raw_opens]
    out["raw_high"] = [float(x) for x in raw_highs]
    out["raw_low"] = [float(x) for x in raw_lows]
    out["raw_close"] = [float(x) for x in raw_closes]
    out["raw_volume"] = [int(x) for x in raw_vols]
    out["open"] = adj_opens
    out["high"] = adj_highs
    out["low"] = adj_lows
    out["close"] = adj_closes
    out["volume"] = adj_vols
    out["split_bonus_factor"] = split_factors_out
    out["dividend_factor"] = div_factors_out
    out["adjustment_factor"] = total_factors_out
    out["adjusted_turnover_inr"] = adj_turnovers_out
    out["price_series_type"] = (
        "TOTAL_RETURN_ADJUSTED" if mode == "total_return" else "SPLIT_BONUS_ADJUSTED"
    )
    out["evaluation_date"] = eval_d
    out["methodology_version"] = NORMALIZATION_METHODOLOGY_VERSION
    out["is_synthetic"] = combined_synth

    sources: list[str] = []
    if "source" in work.columns:
        sources.extend(str(s) for s in work["source"].dropna().unique() if str(s).strip())
    for m in applied_meta:
        s = m.get("source")
        if s and str(s) not in sources:
            sources.append(str(s))

    meta = AdjustmentMetadata(
        evaluation_date=eval_d,
        mode=mode,
        methodology_version=NORMALIZATION_METHODOLOGY_VERSION,
        actions_applied_count=len(applied_meta),
        actions_ignored_future_count=len(future_actions),
        applied_actions=applied_meta,
        is_synthetic=combined_synth,
        sources=sources,
        warnings=warnings,
    )
    return (out, meta) if return_metadata else out
