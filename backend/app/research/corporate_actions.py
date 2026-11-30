"""
StockPile — Phase 1 Stage 1.4 Clean Corporate-Action Pre-Slicing & Quarantine

Protects point-in-time panel construction against `adjust_ohlcv_as_of`'s fail-closed
`ValueError` on `RIGHTS`/`MERGER` events and first-bar ex-dividend crashes without
modifying Stage 1.3 execution semantics or discarding audit provenance.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

import pandas as pd

from backend.app.backtesting.types import CorporateActionEvent
from backend.app.data.normalization.adjuster import adjust_ohlcv_as_of
from backend.app.database.models.market_data import CorporateActionType

_UNSUPPORTED_CA_TYPES = frozenset({CorporateActionType.RIGHTS.value, CorporateActionType.MERGER.value})


@dataclass(frozen=True)
class CleanCASliceResult:
    """Result of slicing clean post-RIGHTS/MERGER history prior to causal adjustment."""

    adjusted_df: pd.DataFrame
    sliced_from_date: date | None
    latest_unsupported_ex_date: date | None
    quarantined_window: bool
    quarantine_reasons: tuple[str, ...]
    quarantined_events: tuple[dict[str, Any], ...]
    warnings: tuple[str, ...]


def _event_to_action_dict(act: CorporateActionEvent | dict[str, Any]) -> dict[str, Any]:
    if isinstance(act, CorporateActionEvent):
        return {
            "instrument_id": act.instrument_id,
            "action_type": act.action_type,
            "ex_date": act.ex_date,
            "record_date": act.record_date,
            "ratio_numerator": act.ratio_numerator,
            "ratio_denominator": act.ratio_denominator,
            "cash_amount": act.cash_amount,
            "notes": act.notes,
            "source": act.source,
            "is_synthetic": bool(act.is_synthetic),
        }
    return {
        "instrument_id": act.get("instrument_id"),
        "action_type": str(act.get("action_type") or "").strip().upper(),
        "ex_date": act["ex_date"],
        "record_date": act.get("record_date"),
        "ratio_numerator": act.get("ratio_numerator"),
        "ratio_denominator": act.get("ratio_denominator"),
        "cash_amount": act.get("cash_amount"),
        "notes": act.get("notes"),
        "source": act.get("source"),
        "is_synthetic": bool(act.get("is_synthetic", False)),
    }


def _extract_bar_date(val: Any) -> date:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    dt_val = pd.to_datetime(val).date()
    return date(dt_val.year, dt_val.month, dt_val.day)


def adjust_ohlcv_clean_slice_as_of(
    prices_df: pd.DataFrame,
    actions: Sequence[CorporateActionEvent | dict[str, Any]] | None,
    *,
    evaluation_date: date,
    mode: Literal["split_bonus_only", "total_return"] = "total_return",
    include_synthetic: bool = False,
    lookback_bars_needed: int = 1,
    lookback_start_date: date | None = None,
    forward_exit_date: date | None = None,
) -> CleanCASliceResult:
    """Slice raw OHLCV cleanly after the latest RIGHTS/MERGER action before causal adjustment.

    Never mutates inputs. Quarantines rather than crashing when:
    1. A `RIGHTS` or `MERGER` event overlaps the active lookback `[lookback_start_date, evaluation_date]`.
    2. A `RIGHTS` or `MERGER` event occurs in `(evaluation_date, forward_exit_date]`.
    3. Truncating strictly post-action (`bar_date > latest_unsupported_ex_date`) leaves fewer
       than `lookback_bars_needed` clean bars up to `evaluation_date`.
    4. Any `DIVIDEND` falls on or before the sliced first bar (`adjuster.py` requires a strictly
       prior bar for `total_return` dividend reinvestment factor).
    """
    if prices_df.empty:
        return CleanCASliceResult(
            adjusted_df=prices_df.copy(deep=True),
            sliced_from_date=None,
            latest_unsupported_ex_date=None,
            quarantined_window=False,
            quarantine_reasons=(),
            quarantined_events=(),
            warnings=(),
        )

    horizon_end = max(evaluation_date, forward_exit_date or evaluation_date)
    work = prices_df.copy(deep=True)
    bar_dates = [_extract_bar_date(v) for v in work["date"]]
    work["_slice_d"] = bar_dates
    work = work.loc[work["_slice_d"] <= evaluation_date].sort_values("_slice_d", kind="mergesort").reset_index(drop=True)

    normalized_actions = [_event_to_action_dict(a) for a in (actions or ())]
    eligible_actions = [
        a
        for a in normalized_actions
        if (include_synthetic or not a["is_synthetic"]) and a["ex_date"] <= horizon_end
    ]

    unsupported_le_eval = [
        a
        for a in eligible_actions
        if a["action_type"] in _UNSUPPORTED_CA_TYPES and a["ex_date"] <= evaluation_date
    ]
    unsupported_fwd = [
        a
        for a in eligible_actions
        if a["action_type"] in _UNSUPPORTED_CA_TYPES
        and evaluation_date < a["ex_date"] <= horizon_end
    ]

    quarantine_reasons: list[str] = []
    quarantined_events: list[dict[str, Any]] = []
    warnings: list[str] = []

    latest_unsupported_ex_date: date | None = (
        max(a["ex_date"] for a in unsupported_le_eval) if unsupported_le_eval else None
    )

    if latest_unsupported_ex_date is not None:
        if lookback_start_date is not None and latest_unsupported_ex_date >= lookback_start_date:
            quarantine_reasons.append("LOOKBACK_UNSUPPORTED_ACTION")
        work = work.loc[work["_slice_d"] > latest_unsupported_ex_date].copy().reset_index(drop=True)
        for act in unsupported_le_eval:
            quarantined_events.append(
                {
                    "action_type": act["action_type"],
                    "ex_date": act["ex_date"].isoformat(),
                    "window": "historical_or_lookback",
                }
            )

    if unsupported_fwd:
        quarantine_reasons.append("FORWARD_UNSUPPORTED_ACTION")
        for act in unsupported_fwd:
            quarantined_events.append(
                {
                    "action_type": act["action_type"],
                    "ex_date": act["ex_date"].isoformat(),
                    "window": "forward_horizon",
                }
            )

    if work.empty:
        if latest_unsupported_ex_date is not None and "INSUFFICIENT_CLEAN_HISTORY_POST_ACTION" not in quarantine_reasons:
            quarantine_reasons.append("INSUFFICIENT_CLEAN_HISTORY_POST_ACTION")
        clean_empty = work.drop(columns=["_slice_d"], errors="ignore")
        return CleanCASliceResult(
            adjusted_df=clean_empty,
            sliced_from_date=None,
            latest_unsupported_ex_date=latest_unsupported_ex_date,
            quarantined_window=bool(quarantine_reasons),
            quarantine_reasons=tuple(quarantine_reasons),
            quarantined_events=tuple(quarantined_events),
            warnings=tuple(warnings),
        )

    sliced_first_date: date = work["_slice_d"].iloc[0]
    clean_df = work.drop(columns=["_slice_d"])

    if len(clean_df) < lookback_bars_needed and latest_unsupported_ex_date is not None:
        if "INSUFFICIENT_CLEAN_HISTORY_POST_ACTION" not in quarantine_reasons:
            quarantine_reasons.append("INSUFFICIENT_CLEAN_HISTORY_POST_ACTION")

    # Actions on/before `sliced_first_date` cannot be backward-applied cleanly:
    # - splits/bonuses have factor 1.0 on all bars >= sliced_first_date;
    # - dividends on sliced_first_date lack a prior close in the clean slice (Quant note L-C).
    slice_actions: list[dict[str, Any]] = []
    skipped_first_bar_divs = 0
    for act in eligible_actions:
        if act["action_type"] in _UNSUPPORTED_CA_TYPES:
            continue
        if act["ex_date"] > evaluation_date:
            continue
        if act["ex_date"] <= sliced_first_date:
            if act["action_type"] == CorporateActionType.DIVIDEND.value and act["ex_date"] == sliced_first_date:
                skipped_first_bar_divs += 1
            continue
        slice_actions.append(act)

    if skipped_first_bar_divs > 0:
        warnings.append(
            f"Excluded {skipped_first_bar_divs} same-day dividend(s) on sliced first bar "
            f"{sliced_first_date.isoformat()} lacking prior clean bar in post-action slice"
        )

    adjusted_df = adjust_ohlcv_as_of(
        clean_df,
        slice_actions,
        evaluation_date=evaluation_date,
        mode=mode,
        return_metadata=False,
    )
    return CleanCASliceResult(
        adjusted_df=adjusted_df,
        sliced_from_date=sliced_first_date,
        latest_unsupported_ex_date=latest_unsupported_ex_date,
        quarantined_window=bool(quarantine_reasons),
        quarantine_reasons=tuple(quarantine_reasons),
        quarantined_events=tuple(quarantined_events),
        warnings=tuple(warnings),
    )
