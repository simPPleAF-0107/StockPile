"""
StockPile — Phase 1 Stage 1.4 Pure Deterministic Atomic Factor Engine

Implements ONLY the registered factor specifications from `specs.py`:
- Simple total returns only (explicitly rejects log returns and dynamic expressions).
- Exact 7-category missingness classification with deterministic precedence
  `INELIGIBLE -> SUSPENDED_OR_ILLIQUID -> UNSUPPORTED_ACCOUNTING -> INSUFFICIENT_PIT_AVAILABILITY
  -> MISSING_SOURCE_DATA -> INSUFFICIENT_HISTORY -> INVALID_DENOMINATOR`.
- Never coerces missing metrics to zero; preserves genuine 0.0 values (FCF, dividends).
"""
from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd

from backend.app.backtesting.data_loader import BarLiquidityRecord
from backend.app.backtesting.types import CorporateActionEvent, MarketCapRecord, PriceBar
from backend.app.data.normalization.corporate_actions import compute_action_ratio
from backend.app.database.models.market_data import CorporateActionType

from .corporate_actions import CleanCASliceResult
from .fundamentals import PITFundamentalSnapshot
from .specs import MISSING_REASON_PRECEDENCE, FactorSpec, MissingReason, get_factor_spec


@dataclass(frozen=True)
class CleanSeriesBuffers:
    """Zero-copy sequence view matching backward-adjusted OHLCV dates/closes/volumes."""

    dates: Sequence[date]
    closes: np.ndarray
    volumes: np.ndarray
    active_cumsum: np.ndarray | None = None


@dataclass(frozen=True)
class LiquidityGateResult:
    """Upstream liquidity & tradability gate outcome for one instrument-date."""

    passed: bool
    missing_reason: MissingReason | None
    adv_20: float | None
    adtv_20_inr: float | None
    active_ratio: float
    used_turnover_fallback: bool
    detail: str = ""


@dataclass(frozen=True)
class AtomicFactorResult:
    """Single un-normalized PIT atomic factor value or explicit classified exclusion."""

    instrument_id: int
    factor_code: str
    value: float | None
    missing_reason: MissingReason | None
    warnings: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


def validate_return_convention(return_convention: str) -> None:
    """Enforce canonical simple total-return contract across all Stage 1.4 computations."""
    if str(return_convention).strip().lower() != "simple":
        raise ValueError(
            f"Unsupported return_convention={return_convention!r}; "
            "Stage 1.4 requires return_convention='simple' and strictly forbids log returns"
        )


def reject_log_return_columns(columns: Any) -> None:
    """Reject pre-computed log-return columns from being fed into factor computations."""
    for col in columns:
        name = str(col).strip().lower()
        if name.startswith(("log_ret", "ln_ret")) or name in {"log_return", "ln_return"}:
            raise ValueError(
                f"Prohibited log-return column {col!r} passed to Stage 1.4 factor engine; "
                "use simple total returns only"
            )


def _finite(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _count_active_bars(
    clean_bars: pd.DataFrame | CleanSeriesBuffers,
    raw_bars_by_date: dict[date, PriceBar],
    window_len: int,
    *,
    offset_end: int = 0,
) -> int:
    """Count non-suspended positive-volume bars across trailing `window_len` entries."""
    if isinstance(clean_bars, CleanSeriesBuffers) and clean_bars.active_cumsum is not None:
        cs = clean_bars.active_cumsum
        n = len(cs)
        end_idx = n - offset_end
        start_idx = end_idx - window_len
        if start_idx <= 0:
            return int(cs[end_idx - 1]) if end_idx > 0 else 0
        return int(cs[end_idx - 1] - cs[start_idx - 1])
    dates_seq, _, _ = _extract_series_arrays(clean_bars)
    end_pos = len(dates_seq) - offset_end
    start_pos = max(0, end_pos - window_len)
    win_dates = dates_seq[start_pos:end_pos]
    return sum(
        1
        for d_val in win_dates
        if (b := raw_bars_by_date.get(d_val)) is not None and not b.is_suspended and b.volume > 0
    )


def _extract_series_arrays(
    clean_bars: pd.DataFrame | CleanSeriesBuffers,
) -> tuple[Sequence[date], np.ndarray, np.ndarray]:
    if isinstance(clean_bars, CleanSeriesBuffers):
        return clean_bars.dates, clean_bars.closes, clean_bars.volumes
    if clean_bars.empty:
        return (), np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)
    return (
        clean_bars["date"].tolist(),
        pd.to_numeric(clean_bars["close"], errors="coerce").to_numpy(dtype=np.float64),
        pd.to_numeric(clean_bars["volume"], errors="coerce").to_numpy(dtype=np.float64),
    )


def evaluate_upstream_liquidity_gate(
    *,
    clean_bars_df: pd.DataFrame | CleanSeriesBuffers,
    raw_bars_by_date: dict[date, PriceBar],
    bar_liquidity_by_date: dict[date, BarLiquidityRecord] | None,
    as_of_date: date,
    min_adv_20: float = 10_000.0,
    min_adtv_20_inr: float = 0.0,
    min_active_ratio: float = 0.85,
    lookback_window_for_activity: int = 20,
    latest_bar_max_age_sessions: int = 1,
    session_index_map: dict[date, int] | None = None,
    raw_tail_dates: Sequence[date] | None = None,
    include_synthetic: bool = True,
) -> LiquidityGateResult:
    """Evaluate upstream tradability, activity, split-adjusted ADV_20, and rupee ADTV_20."""
    bar_t = raw_bars_by_date.get(as_of_date)
    if bar_t is not None and not include_synthetic and bar_t.is_synthetic:
        bar_t = None
    if bar_t is None:
        return LiquidityGateResult(
            passed=False,
            missing_reason=MissingReason.SUSPENDED_OR_ILLIQUID,
            adv_20=None,
            adtv_20_inr=None,
            active_ratio=0.0,
            used_turnover_fallback=False,
            detail="Missing bar on evaluation date",
        )
    if bar_t.is_suspended or bar_t.volume <= 0 or bar_t.close <= 0:
        return LiquidityGateResult(
            passed=False,
            missing_reason=MissingReason.SUSPENDED_OR_ILLIQUID,
            adv_20=None,
            adtv_20_inr=None,
            active_ratio=0.0,
            used_turnover_fallback=False,
            detail="Suspended or zero-volume bar on evaluation date",
        )

    dates_seq, _, vols_arr = _extract_series_arrays(clean_bars_df)
    n_clean = len(dates_seq)
    using_raw_fallback = False
    eff_dates_seq: Sequence[date] = dates_seq
    eff_vols_arr: np.ndarray = vols_arr

    # When clean bars are truncated post-RIGHTS/MERGER (<20 bars), inspect raw trailing bars so
    # quarantined CA windows are classified as UNSUPPORTED_ACCOUNTING rather than INSUFFICIENT_HISTORY.
    if n_clean < 20:
        if raw_tail_dates is not None:
            raw_seq = [
                d
                for d in raw_tail_dates
                if d <= as_of_date
                and (b := raw_bars_by_date.get(d)) is not None
                and (include_synthetic or not b.is_synthetic)
            ][-20:]
        else:
            raw_seq = sorted(
                d
                for d, b in raw_bars_by_date.items()
                if d <= as_of_date and (include_synthetic or not b.is_synthetic)
            )[-20:]
        if len(raw_seq) >= 20:
            using_raw_fallback = True
            eff_dates_seq = raw_seq
            eff_vols_arr = np.asarray(
                [float(raw_bars_by_date[d].volume) for d in raw_seq],
                dtype=np.float64,
            )
            n_clean = len(raw_seq)
        elif raw_seq:
            active_raw = sum(
                1
                for d_val in raw_seq
                if (b := raw_bars_by_date.get(d_val)) is not None and not b.is_suspended and b.volume > 0
            )
            ratio_raw = active_raw / float(len(raw_seq))
            if ratio_raw < min_active_ratio:
                return LiquidityGateResult(
                    passed=False,
                    missing_reason=MissingReason.SUSPENDED_OR_ILLIQUID,
                    adv_20=None,
                    adtv_20_inr=None,
                    active_ratio=ratio_raw,
                    used_turnover_fallback=False,
                    detail="Insufficient active ratio in short raw bar history",
                )

    if session_index_map and as_of_date in session_index_map and n_clean > 0:
        cur_idx = session_index_map[as_of_date]
        # Walk backwards over the trailing dates to locate latest non-suspended session
        latest_valid_d: date | None = None
        for d_cand in reversed(eff_dates_seq):
            b_cand = raw_bars_by_date.get(d_cand)
            if b_cand is not None and (not b_cand.is_suspended) and b_cand.volume > 0 and d_cand in session_index_map:
                latest_valid_d = d_cand
                break
        if latest_valid_d is not None and (cur_idx - session_index_map[latest_valid_d]) > latest_bar_max_age_sessions:
            return LiquidityGateResult(
                passed=False,
                missing_reason=MissingReason.SUSPENDED_OR_ILLIQUID,
                adv_20=None,
                adtv_20_inr=None,
                active_ratio=0.0,
                used_turnover_fallback=False,
                detail="Stale quote beyond allowed session age",
            )

    if n_clean < 20:
        return LiquidityGateResult(
            passed=False,
            missing_reason=MissingReason.INSUFFICIENT_HISTORY,
            adv_20=None,
            adtv_20_inr=None,
            active_ratio=0.0,
            used_turnover_fallback=False,
            detail="Fewer than 20 clean bars for ADV_20 calculation",
        )

    tail_vols = eff_vols_arr[-20:]
    if not np.all(np.isfinite(tail_vols)):
        return LiquidityGateResult(
            passed=False,
            missing_reason=MissingReason.SUSPENDED_OR_ILLIQUID,
            adv_20=None,
            adtv_20_inr=None,
            active_ratio=0.0,
            used_turnover_fallback=False,
            detail="Non-finite volume inside ADV_20 window",
        )
    adv_20 = float(np.mean(tail_vols))
    if not math.isfinite(adv_20) or adv_20 < min_adv_20:
        return LiquidityGateResult(
            passed=False,
            missing_reason=MissingReason.SUSPENDED_OR_ILLIQUID,
            adv_20=adv_20,
            adtv_20_inr=None,
            active_ratio=0.0,
            used_turnover_fallback=False,
            detail=f"ADV_20 ({adv_20}) below min_adv_20={min_adv_20}",
        )

    tail_dates = eff_dates_seq[-20:]
    turnovers: list[float] = []
    used_fallback = False
    if min_adtv_20_inr > 0:
        for d_val in tail_dates:
            b_raw = raw_bars_by_date.get(d_val)
            liq_rec = bar_liquidity_by_date.get(d_val) if bar_liquidity_by_date else None
            if liq_rec is not None and liq_rec.turnover_inr is not None:
                turnovers.append(float(liq_rec.turnover_inr))
            elif b_raw is not None and b_raw.close > 0 and b_raw.volume >= 0:
                turnovers.append(float(b_raw.close) * float(b_raw.volume))
                used_fallback = True
        adtv_20: float | None = float(np.median(turnovers)) if turnovers else None
        if adtv_20 is None or not math.isfinite(adtv_20) or adtv_20 < min_adtv_20_inr:
            return LiquidityGateResult(
                passed=False,
                missing_reason=MissingReason.SUSPENDED_OR_ILLIQUID,
                adv_20=adv_20,
                adtv_20_inr=adtv_20,
                active_ratio=0.0,
                used_turnover_fallback=used_fallback,
                detail=f"ADTV_20 ({adtv_20}) below min_adtv_20_inr={min_adtv_20_inr}",
            )
    else:
        adtv_20 = None

    win = max(20, lookback_window_for_activity)
    eff_len = min(win, n_clean)
    if using_raw_fallback:
        active_count = sum(
            1
            for d_val in eff_dates_seq[-eff_len:]
            if (b := raw_bars_by_date.get(d_val)) is not None and not b.is_suspended and b.volume > 0
        )
    else:
        active_count = _count_active_bars(clean_bars_df, raw_bars_by_date, eff_len)
    active_ratio = active_count / float(eff_len) if eff_len > 0 else 0.0
    if active_ratio < min_active_ratio:
        return LiquidityGateResult(
            passed=False,
            missing_reason=MissingReason.SUSPENDED_OR_ILLIQUID,
            adv_20=adv_20,
            adtv_20_inr=adtv_20,
            active_ratio=active_ratio,
            used_turnover_fallback=used_fallback,
            detail=f"Active trading ratio {active_ratio:.3f} below min_active_ratio={min_active_ratio}",
        )

    return LiquidityGateResult(
        passed=True,
        missing_reason=None,
        adv_20=adv_20,
        adtv_20_inr=adtv_20,
        active_ratio=active_ratio,
        used_turnover_fallback=used_fallback,
    )


def resolve_highest_precedence_reason(reasons: list[MissingReason]) -> MissingReason:
    """Pick the deterministic single reason code according to `4 -> 5 -> 6 -> 7 -> 1 -> 2 -> 3`."""
    for code in MISSING_REASON_PRECEDENCE:
        if code in reasons:
            return code
    return MissingReason.MISSING_SOURCE_DATA


def _latest_valid_mcap_inr(
    market_caps: list[MarketCapRecord],
    as_of_date: date,
    *,
    include_synthetic: bool,
    session_index_map: dict[date, int] | None,
    max_age_sessions: int = 5,
    sorted_mcap_dates: list[date] | None = None,
) -> tuple[float | None, MissingReason | None]:
    latest: MarketCapRecord | None = None
    if sorted_mcap_dates is not None and len(sorted_mcap_dates) == len(market_caps):
        idx = bisect_right(sorted_mcap_dates, as_of_date) - 1
        while idx >= 0:
            cand = market_caps[idx]
            if include_synthetic or not cand.is_synthetic:
                latest = cand
                break
            idx -= 1
    else:
        cands = [
            mc
            for mc in market_caps
            if mc.trading_date <= as_of_date and (include_synthetic or not mc.is_synthetic)
        ]
        if cands:
            latest = max(cands, key=lambda r: r.trading_date)
    if latest is None:
        return None, MissingReason.MISSING_SOURCE_DATA
    if session_index_map and as_of_date in session_index_map and latest.trading_date in session_index_map:
        age = session_index_map[as_of_date] - session_index_map[latest.trading_date]
    else:
        age = (as_of_date - latest.trading_date).days
    if age > max_age_sessions:
        return None, MissingReason.INSUFFICIENT_PIT_AVAILABILITY
    mcap_val = float(latest.market_cap_inr)
    if not math.isfinite(mcap_val) or mcap_val <= 0:
        return None, MissingReason.INVALID_DENOMINATOR
    return mcap_val, None


def _compute_simple_total_return_momentum(
    clean_bars: pd.DataFrame | CleanSeriesBuffers,
    raw_bars_by_date: dict[date, PriceBar],
    lookback_sessions: int,
    skip_recent: int,
    min_bars: int,
    min_active_ratio: float,
) -> tuple[float | None, MissingReason | None]:
    dates_seq, closes, _ = _extract_series_arrays(clean_bars)
    if len(dates_seq) < min_bars:
        avail_n = len(dates_seq)
        if avail_n > 0:
            active_avail = _count_active_bars(clean_bars, raw_bars_by_date, avail_n)
            if (active_avail / float(avail_n)) < min_active_ratio:
                return None, MissingReason.SUSPENDED_OR_ILLIQUID
        return None, MissingReason.INSUFFICIENT_HISTORY
    active = _count_active_bars(clean_bars, raw_bars_by_date, min_bars)
    if (active / float(min_bars)) < min_active_ratio:
        return None, MissingReason.SUSPENDED_OR_ILLIQUID

    p_start = float(closes[-(lookback_sessions + 1)])
    p_end = float(closes[-(skip_recent + 1)])
    if not (math.isfinite(p_start) and math.isfinite(p_end)) or p_start <= 0 or p_end <= 0:
        return None, MissingReason.INVALID_DENOMINATOR
    return float((p_end / p_start) - 1.0), None


def _compute_realized_vol_factor(
    clean_bars: pd.DataFrame | CleanSeriesBuffers,
    raw_bars_by_date: dict[date, PriceBar],
    window_returns: int,
    min_bars: int,
    min_active_ratio: float,
) -> tuple[float | None, MissingReason | None]:
    dates_seq, closes_all, _ = _extract_series_arrays(clean_bars)
    if len(dates_seq) < min_bars:
        avail_n = len(dates_seq)
        if avail_n > 0:
            active_avail = _count_active_bars(clean_bars, raw_bars_by_date, avail_n)
            if (active_avail / float(avail_n)) < min_active_ratio:
                return None, MissingReason.SUSPENDED_OR_ILLIQUID
        return None, MissingReason.INSUFFICIENT_HISTORY
    ret_len = min_bars - 1
    active = _count_active_bars(clean_bars, raw_bars_by_date, ret_len)
    if (active / float(ret_len)) < min_active_ratio:
        return None, MissingReason.SUSPENDED_OR_ILLIQUID

    closes = closes_all[-min_bars:]
    if not np.all(np.isfinite(closes)) or np.any(closes <= 0):
        return None, MissingReason.INVALID_DENOMINATOR
    daily_rets = (closes[1:] / closes[:-1]) - 1.0
    if len(daily_rets) < window_returns:
        return None, MissingReason.INSUFFICIENT_HISTORY
    vol = float(np.std(daily_rets[-window_returns:], ddof=1) * math.sqrt(252.0))
    if not math.isfinite(vol) or vol <= 1e-6:
        return None, MissingReason.INVALID_DENOMINATOR
    return -vol, None


def _compute_div_yield_ttm(
    *,
    clean_split_bars: pd.DataFrame | CleanSeriesBuffers,
    raw_bars_by_date: dict[date, PriceBar],
    actions: tuple[CorporateActionEvent, ...],
    as_of_date: date,
    listed_date: date | None,
    include_synthetic: bool,
    min_bars: int,
) -> tuple[float | None, MissingReason | None]:
    bar_t = raw_bars_by_date.get(as_of_date)
    if bar_t is not None and not include_synthetic and bar_t.is_synthetic:
        bar_t = None
    if bar_t is None:
        return None, MissingReason.MISSING_SOURCE_DATA
    if bar_t.is_suspended or bar_t.volume <= 0:
        return None, MissingReason.SUSPENDED_OR_ILLIQUID
    if bar_t.close <= 0:
        return None, MissingReason.INVALID_DENOMINATOR

    dates_seq, _, _ = _extract_series_arrays(clean_split_bars)
    if len(dates_seq) < min_bars:
        return None, MissingReason.INSUFFICIENT_HISTORY
    if listed_date is not None and (as_of_date - listed_date).days < 365:
        return None, MissingReason.INSUFFICIENT_HISTORY

    p_raw = float(bar_t.close)

    win_start = as_of_date - timedelta(days=365)
    eligible_acts = [
        a
        for a in actions
        if (include_synthetic or not a.is_synthetic) and a.ex_date <= as_of_date
    ]
    split_events = [
        a
        for a in eligible_acts
        if a.action_type in (CorporateActionType.SPLIT.value, CorporateActionType.BONUS.value)
    ]
    div_sum = 0.0
    for act in eligible_acts:
        if act.action_type != CorporateActionType.DIVIDEND.value:
            continue
        if not (win_start < act.ex_date <= as_of_date) or act.cash_amount is None:
            continue
        cash = float(act.cash_amount)
        if not math.isfinite(cash) or cash < 0:
            continue
        # Quant Note L-C: include same-day e_d <= e_s <= t so pre-split cash dividends match date-t shares
        inv_split_mult = Decimal("1")
        for s_act in split_events:
            if act.ex_date <= s_act.ex_date <= as_of_date:
                ratio = compute_action_ratio(s_act.ratio_numerator, s_act.ratio_denominator)
                inv_split_mult *= Decimal("1") / ratio
        div_sum += cash * float(inv_split_mult)

    return float(div_sum / p_raw), None


def _compute_amihud_20d(
    *,
    clean_tr_bars: pd.DataFrame | CleanSeriesBuffers,
    raw_bars_by_date: dict[date, PriceBar],
    bar_liquidity_by_date: dict[date, BarLiquidityRecord] | None,
) -> tuple[float | None, MissingReason | None, bool]:
    dates_seq, closes_all, _ = _extract_series_arrays(clean_tr_bars)
    if len(dates_seq) < 21:
        return None, MissingReason.INSUFFICIENT_HISTORY, False
    closes = closes_all[-21:]
    if not np.all(np.isfinite(closes)) or np.any(closes <= 0):
        return None, MissingReason.INVALID_DENOMINATOR, False
    rets = np.abs((closes[1:] / closes[:-1]) - 1.0)
    dates_20 = dates_seq[-20:]
    ratios: list[float] = []
    used_fallback = False
    for r_abs, d_val in zip(rets, dates_20):
        liq_rec = bar_liquidity_by_date.get(d_val) if bar_liquidity_by_date else None
        if liq_rec is not None and liq_rec.turnover_inr is not None and liq_rec.turnover_inr > 0:
            turn = float(liq_rec.turnover_inr)
        else:
            b_raw = raw_bars_by_date.get(d_val)
            if b_raw is None or b_raw.close <= 0 or b_raw.volume <= 0:
                return None, MissingReason.INVALID_DENOMINATOR, used_fallback
            turn = float(b_raw.close) * float(b_raw.volume)
            used_fallback = True
        if turn <= 0:
            return None, MissingReason.INVALID_DENOMINATOR, used_fallback
        ratios.append(float(r_abs) / turn)
    if not ratios:
        return None, MissingReason.INSUFFICIENT_HISTORY, used_fallback
    return float(np.mean(ratios)), None, used_fallback


def _check_fund_component_readiness(
    fund_snapshot: PITFundamentalSnapshot | None,
    *,
    ages: tuple[int | None, ...],
    required_values: tuple[float | None, ...],
    max_age: int | None,
    prior_year_values: tuple[float | None, ...] = (),
) -> MissingReason | None:
    """Enforce `7 (PIT/stale) -> 1 (missing source) -> 2 (missing prior-year history)` cleanly."""
    if fund_snapshot is None:
        return MissingReason.INSUFFICIENT_PIT_AVAILABILITY
    has_missing_age = False
    for age in ages:
        if age is None:
            has_missing_age = True
        elif max_age is not None and age > max_age:
            return MissingReason.INSUFFICIENT_PIT_AVAILABILITY
    if has_missing_age:
        if fund_snapshot.has_pit_excluded_filings:
            return MissingReason.INSUFFICIENT_PIT_AVAILABILITY
        return MissingReason.MISSING_SOURCE_DATA
    if any(v is None for v in required_values):
        return MissingReason.MISSING_SOURCE_DATA
    if any(v is None for v in prior_year_values):
        return MissingReason.INSUFFICIENT_HISTORY
    return None


def compute_atomic_factor_for_instrument(
    *,
    instrument_id: int,
    factor_code: str,
    version: str = "1.0.0",
    as_of_date: date,
    listed_date: date | None,
    eligible_in_universe: bool,
    liquidity_gate: LiquidityGateResult,
    clean_tr_slice: CleanCASliceResult | None,
    clean_split_slice: CleanCASliceResult | None,
    raw_bars_by_date: dict[date, PriceBar],
    bar_liquidity_by_date: dict[date, BarLiquidityRecord] | None,
    actions: tuple[CorporateActionEvent, ...],
    market_caps: list[MarketCapRecord],
    fund_snapshot: PITFundamentalSnapshot | None,
    causal_beta: float | None,
    include_synthetic: bool,
    session_index_map: dict[date, int] | None = None,
    return_convention: str = "simple",
    clean_tr_buffers: CleanSeriesBuffers | None = None,
    clean_split_buffers: CleanSeriesBuffers | None = None,
    sorted_mcap_dates: list[date] | None = None,
    max_fundamental_age_override: int | None = None,
) -> AtomicFactorResult:
    """Evaluate a single registered factor with strict 7-category precedence (`4->5->6->7->1->2->3`)."""
    validate_return_convention(return_convention)
    spec: FactorSpec = get_factor_spec(factor_code, version).spec

    # Priority (4): INELIGIBLE_SECURITY
    if not eligible_in_universe:
        return AtomicFactorResult(
            instrument_id=instrument_id,
            factor_code=factor_code,
            value=None,
            missing_reason=MissingReason.INELIGIBLE_SECURITY,
        )

    # Priority (5): SUSPENDED_OR_ILLIQUID (defer Priority (2) INSUFFICIENT_HISTORY behind 6/7/1)
    if not liquidity_gate.passed and liquidity_gate.missing_reason == MissingReason.SUSPENDED_OR_ILLIQUID:
        return AtomicFactorResult(
            instrument_id=instrument_id,
            factor_code=factor_code,
            value=None,
            missing_reason=MissingReason.SUSPENDED_OR_ILLIQUID,
        )
    liq_short_reason: MissingReason | None = (
        MissingReason.INSUFFICIENT_HISTORY
        if (not liquidity_gate.passed and liquidity_gate.missing_reason == MissingReason.INSUFFICIENT_HISTORY)
        else None
    )

    warnings: list[str] = []
    if factor_code == "rev_5d":
        warnings.append("DIAGNOSTIC_TURNOVER_STRESS_ONLY")

    def _reject(
        reasons: list[MissingReason | None],
        *,
        metadata: dict[str, Any] | None = None,
    ) -> AtomicFactorResult:
        non_null = [r for r in reasons if r is not None]
        chosen = resolve_highest_precedence_reason(non_null) if non_null else MissingReason.MISSING_SOURCE_DATA
        return AtomicFactorResult(
            instrument_id=instrument_id,
            factor_code=factor_code,
            value=None,
            missing_reason=chosen,
            warnings=tuple(warnings),
            metadata=metadata or {},
        )

    # Priority (6): UNSUPPORTED_ACCOUNTING (CA quarantine / invalid unit / Financial exclusion)
    active_buffers: CleanSeriesBuffers | None = None
    ca_missing_reason: MissingReason | None = None
    if spec.adjustment_mode != "none":
        active_slice = clean_split_slice if spec.adjustment_mode == "split_bonus_only" else clean_tr_slice
        active_buffers = clean_split_buffers if spec.adjustment_mode == "split_bonus_only" else clean_tr_buffers
        if active_slice is not None and active_slice.quarantined_window:
            return AtomicFactorResult(
                instrument_id=instrument_id,
                factor_code=factor_code,
                value=None,
                missing_reason=MissingReason.UNSUPPORTED_ACCOUNTING,
                metadata={"quarantine_reasons": list(active_slice.quarantine_reasons)},
            )
        if active_slice is None or (active_buffers is None and active_slice.adjusted_df.empty):
            ca_missing_reason = MissingReason.MISSING_SOURCE_DATA
        elif active_buffers is None and not active_slice.adjusted_df.empty:
            reject_log_return_columns(active_slice.adjusted_df.columns)

    if spec.max_fundamental_age_sessions is not None:
        if fund_snapshot is not None and fund_snapshot.has_invalid_unit:
            return AtomicFactorResult(
                instrument_id=instrument_id,
                factor_code=factor_code,
                value=None,
                missing_reason=MissingReason.UNSUPPORTED_ACCOUNTING,
                metadata={"unit_error": fund_snapshot.unit_error},
            )
        if spec.financial_sector_policy == "exclude" and fund_snapshot is not None and fund_snapshot.is_financial_sector:
            return AtomicFactorResult(
                instrument_id=instrument_id,
                factor_code=factor_code,
                value=None,
                missing_reason=MissingReason.UNSUPPORTED_ACCOUNTING,
            )

    if ca_missing_reason is not None:
        return _reject([ca_missing_reason, liq_short_reason])

    tr_input: pd.DataFrame | CleanSeriesBuffers | None = (
        clean_tr_buffers if clean_tr_buffers is not None else (clean_tr_slice.adjusted_df if clean_tr_slice else None)
    )
    sp_input: pd.DataFrame | CleanSeriesBuffers | None = (
        clean_split_buffers if clean_split_buffers is not None else (clean_split_slice.adjusted_df if clean_split_slice else None)
    )

    # ── Price & Market Factors ─────────────────────────────────────────
    if factor_code == "mom_12_1":
        assert tr_input is not None
        val, err = _compute_simple_total_return_momentum(
            tr_input,
            raw_bars_by_date,
            252,
            21,
            spec.min_history_bars,
            spec.min_active_ratio,
        )
        if err is not None or liq_short_reason is not None:
            return _reject([err, liq_short_reason])
        return AtomicFactorResult(instrument_id, factor_code, val, None, tuple(warnings))

    if factor_code == "mom_6_1":
        assert tr_input is not None
        val, err = _compute_simple_total_return_momentum(
            tr_input,
            raw_bars_by_date,
            126,
            21,
            spec.min_history_bars,
            spec.min_active_ratio,
        )
        if err is not None or liq_short_reason is not None:
            return _reject([err, liq_short_reason])
        return AtomicFactorResult(instrument_id, factor_code, val, None, tuple(warnings))

    if factor_code == "mom_sector_rel":
        assert tr_input is not None
        val, err = _compute_simple_total_return_momentum(
            tr_input,
            raw_bars_by_date,
            252,
            21,
            spec.min_history_bars,
            spec.min_active_ratio,
        )
        if err is not None or liq_short_reason is not None:
            return _reject([err, liq_short_reason])
        return AtomicFactorResult(instrument_id, factor_code, val, None, tuple(warnings))

    if factor_code in ("low_vol_60d", "low_vol_20d", "low_vol_252d"):
        assert tr_input is not None
        val, err = _compute_realized_vol_factor(
            tr_input,
            raw_bars_by_date,
            spec.lookback_sessions,
            spec.min_history_bars,
            spec.min_active_ratio,
        )
        if err is not None or liq_short_reason is not None:
            return _reject([err, liq_short_reason])
        return AtomicFactorResult(instrument_id, factor_code, val, None, tuple(warnings))

    if factor_code in ("rev_1m", "rev_5d"):
        assert tr_input is not None
        d_seq, c_arr, _ = _extract_series_arrays(tr_input)
        avail_n = min(len(d_seq), spec.min_history_bars)
        if avail_n > 0:
            active = _count_active_bars(tr_input, raw_bars_by_date, avail_n)
            if (active / float(avail_n)) < spec.min_active_ratio:
                return _reject([MissingReason.SUSPENDED_OR_ILLIQUID])
        mcap_err_rev: MissingReason | None = None
        if factor_code == "rev_1m":
            _, mcap_err_rev = _latest_valid_mcap_inr(
                market_caps,
                as_of_date,
                include_synthetic=include_synthetic,
                session_index_map=session_index_map,
                sorted_mcap_dates=sorted_mcap_dates,
            )
        hist_err = MissingReason.INSUFFICIENT_HISTORY if len(d_seq) < spec.min_history_bars else None
        if mcap_err_rev is not None or hist_err is not None or liq_short_reason is not None:
            return _reject([mcap_err_rev, hist_err, liq_short_reason])
        p0 = float(c_arr[-spec.min_history_bars])
        p1 = float(c_arr[-1])
        if not (math.isfinite(p0) and math.isfinite(p1)) or p0 <= 0 or p1 <= 0:
            return _reject([MissingReason.INVALID_DENOMINATOR])
        return AtomicFactorResult(instrument_id, factor_code, -((p1 / p0) - 1.0), None, tuple(warnings))

    if factor_code == "liq_amihud":
        assert tr_input is not None
        val, err, used_fb = _compute_amihud_20d(
            clean_tr_bars=tr_input,
            raw_bars_by_date=raw_bars_by_date,
            bar_liquidity_by_date=bar_liquidity_by_date,
        )
        if used_fb:
            warnings.append("AMIHUD_TURNOVER_FALLBACK_CLOSE_X_VOL")
        if err is not None or liq_short_reason is not None:
            return _reject([err, liq_short_reason])
        return AtomicFactorResult(instrument_id, factor_code, val, None, tuple(warnings))

    if factor_code == "size_ln_mcap":
        mcap, m_err = _latest_valid_mcap_inr(
            market_caps,
            as_of_date,
            include_synthetic=include_synthetic,
            session_index_map=session_index_map,
            sorted_mcap_dates=sorted_mcap_dates,
        )
        if m_err is not None or mcap is None or liq_short_reason is not None:
            return _reject([m_err, liq_short_reason])
        return AtomicFactorResult(instrument_id, factor_code, -math.log(mcap), None)

    if factor_code == "beta_252d":
        assert tr_input is not None
        d_seq, _, _ = _extract_series_arrays(tr_input)
        win_len_b = min(len(d_seq), 252)
        if win_len_b > 0:
            active_b = _count_active_bars(tr_input, raw_bars_by_date, win_len_b)
            if (active_b / float(win_len_b)) < spec.min_active_ratio:
                return _reject([MissingReason.SUSPENDED_OR_ILLIQUID])
        if len(d_seq) < spec.min_history_bars or liq_short_reason is not None:
            return _reject([MissingReason.INSUFFICIENT_HISTORY])
        if causal_beta is None or not math.isfinite(causal_beta):
            return _reject([MissingReason.MISSING_SOURCE_DATA])
        return AtomicFactorResult(instrument_id, factor_code, -causal_beta, None)

    if factor_code == "div_yield_ttm":
        assert sp_input is not None
        val, err = _compute_div_yield_ttm(
            clean_split_bars=sp_input,
            raw_bars_by_date=raw_bars_by_date,
            actions=actions,
            as_of_date=as_of_date,
            listed_date=listed_date,
            include_synthetic=include_synthetic,
            min_bars=spec.min_history_bars,
        )
        if err is not None or liq_short_reason is not None:
            return _reject([err, liq_short_reason])
        return AtomicFactorResult(instrument_id, factor_code, val, None)

    # ── Fundamental & Hybrid Accounting Factors ────────────────────────
    if fund_snapshot is None:
        return _reject([MissingReason.INSUFFICIENT_PIT_AVAILABILITY, liq_short_reason])

    max_age = (
        max_fundamental_age_override
        if max_fundamental_age_override is not None
        else spec.max_fundamental_age_sessions
    )

    if factor_code == "val_ep_ttm":
        mcap, m_err = _latest_valid_mcap_inr(
            market_caps,
            as_of_date,
            include_synthetic=include_synthetic,
            session_index_map=session_index_map,
            sorted_mcap_dates=sorted_mcap_dates,
        )
        f_err = _check_fund_component_readiness(
            fund_snapshot,
            ages=(fund_snapshot.pnl_age_sessions,),
            required_values=(fund_snapshot.net_profit_ttm,),
            max_age=max_age,
        )
        if m_err is not None or mcap is None or f_err is not None or liq_short_reason is not None:
            return _reject([m_err, f_err, liq_short_reason])
        assert fund_snapshot.net_profit_ttm is not None
        return AtomicFactorResult(instrument_id, factor_code, fund_snapshot.net_profit_ttm / mcap, None)

    if factor_code == "val_bm_pit":
        mcap, m_err = _latest_valid_mcap_inr(
            market_caps,
            as_of_date,
            include_synthetic=include_synthetic,
            session_index_map=session_index_map,
            sorted_mcap_dates=sorted_mcap_dates,
        )
        f_err = _check_fund_component_readiness(
            fund_snapshot,
            ages=(fund_snapshot.bs_age_sessions,),
            required_values=(fund_snapshot.book_equity_pit,),
            max_age=max_age,
        )
        if m_err is not None or mcap is None or f_err is not None or liq_short_reason is not None:
            return _reject([m_err, f_err, liq_short_reason])
        assert fund_snapshot.book_equity_pit is not None
        val_meta = {"negative_book_equity": fund_snapshot.book_equity_pit <= 0}
        return AtomicFactorResult(instrument_id, factor_code, fund_snapshot.book_equity_pit / mcap, None, metadata=val_meta)

    if factor_code == "val_fcfp_ttm":
        mcap, m_err = _latest_valid_mcap_inr(
            market_caps,
            as_of_date,
            include_synthetic=include_synthetic,
            session_index_map=session_index_map,
            sorted_mcap_dates=sorted_mcap_dates,
        )
        f_err = _check_fund_component_readiness(
            fund_snapshot,
            ages=(fund_snapshot.cf_age_sessions,),
            required_values=(fund_snapshot.free_cash_flow_ttm,),
            max_age=max_age,
        )
        if m_err is not None or mcap is None or f_err is not None or liq_short_reason is not None:
            return _reject([m_err, f_err, liq_short_reason])
        assert fund_snapshot.free_cash_flow_ttm is not None
        return AtomicFactorResult(instrument_id, factor_code, fund_snapshot.free_cash_flow_ttm / mcap, None)

    if factor_code == "qual_roe_ttm":
        f_err = _check_fund_component_readiness(
            fund_snapshot,
            ages=(fund_snapshot.pnl_age_sessions, fund_snapshot.bs_age_sessions),
            required_values=(fund_snapshot.net_profit_ttm, fund_snapshot.book_equity_pit),
            max_age=max_age,
            prior_year_values=(fund_snapshot.book_equity_prev_1y,),
        )
        if f_err is not None or liq_short_reason is not None:
            return _reject([f_err, liq_short_reason])
        te_cur = fund_snapshot.book_equity_pit
        te_prev = fund_snapshot.book_equity_prev_1y
        assert fund_snapshot.net_profit_ttm is not None and te_cur is not None and te_prev is not None
        if te_cur <= 0 or te_prev <= 0:
            return _reject([MissingReason.INVALID_DENOMINATOR])
        avg_te = 0.5 * (te_cur + te_prev)
        return AtomicFactorResult(instrument_id, factor_code, fund_snapshot.net_profit_ttm / avg_te, None)

    if factor_code == "qual_roce":
        f_err = _check_fund_component_readiness(
            fund_snapshot,
            ages=(fund_snapshot.pnl_age_sessions, fund_snapshot.bs_age_sessions),
            required_values=(fund_snapshot.ebit_ttm, fund_snapshot.total_assets, fund_snapshot.current_liabilities),
            max_age=max_age,
        )
        if f_err is not None or liq_short_reason is not None:
            return _reject([f_err, liq_short_reason])
        assert (
            fund_snapshot.ebit_ttm is not None
            and fund_snapshot.total_assets is not None
            and fund_snapshot.current_liabilities is not None
        )
        cap_emp = fund_snapshot.total_assets - fund_snapshot.current_liabilities
        if not math.isfinite(cap_emp) or cap_emp <= 0:
            return _reject([MissingReason.INVALID_DENOMINATOR])
        return AtomicFactorResult(instrument_id, factor_code, fund_snapshot.ebit_ttm / cap_emp, None)

    if factor_code == "qual_gp_ta":
        f_err = _check_fund_component_readiness(
            fund_snapshot,
            ages=(fund_snapshot.pnl_age_sessions, fund_snapshot.bs_age_sessions),
            required_values=(fund_snapshot.gross_profit_ttm, fund_snapshot.total_assets),
            max_age=max_age,
        )
        if f_err is not None or liq_short_reason is not None:
            return _reject([f_err, liq_short_reason])
        assert fund_snapshot.gross_profit_ttm is not None and fund_snapshot.total_assets is not None
        if fund_snapshot.total_assets <= 0:
            return _reject([MissingReason.INVALID_DENOMINATOR])
        return AtomicFactorResult(instrument_id, factor_code, fund_snapshot.gross_profit_ttm / fund_snapshot.total_assets, None)

    if factor_code == "qual_accruals":
        f_err = _check_fund_component_readiness(
            fund_snapshot,
            ages=(fund_snapshot.pnl_age_sessions, fund_snapshot.cf_age_sessions, fund_snapshot.bs_age_sessions),
            required_values=(
                fund_snapshot.net_profit_ttm,
                fund_snapshot.operating_cash_flow_ttm,
                fund_snapshot.total_assets,
            ),
            max_age=max_age,
        )
        if f_err is not None or liq_short_reason is not None:
            return _reject([f_err, liq_short_reason])
        assert (
            fund_snapshot.net_profit_ttm is not None
            and fund_snapshot.operating_cash_flow_ttm is not None
            and fund_snapshot.total_assets is not None
        )
        if fund_snapshot.total_assets <= 0:
            return _reject([MissingReason.INVALID_DENOMINATOR])
        val = -(fund_snapshot.net_profit_ttm - fund_snapshot.operating_cash_flow_ttm) / fund_snapshot.total_assets
        return AtomicFactorResult(instrument_id, factor_code, val, None)

    if factor_code == "qual_piotroski":
        p_age = fund_snapshot.piotroski_age_sessions
        if p_age is None:
            if (
                fund_snapshot.has_null_published_at_filings
                or fund_snapshot.has_pit_excluded_annual_filings
                or (fund_snapshot.has_pit_excluded_filings and fund_snapshot.bs_age_sessions is None)
            ):
                p_err: MissingReason | None = MissingReason.INSUFFICIENT_PIT_AVAILABILITY
            elif max_age is not None and fund_snapshot.bs_age_sessions is not None and fund_snapshot.bs_age_sessions > max_age:
                p_err = MissingReason.INSUFFICIENT_PIT_AVAILABILITY
            elif not fund_snapshot.has_any_filings:
                p_err = MissingReason.MISSING_SOURCE_DATA
            else:
                p_err = MissingReason.INSUFFICIENT_HISTORY
        elif max_age is not None and p_age > max_age:
            p_err = MissingReason.INSUFFICIENT_PIT_AVAILABILITY
        elif fund_snapshot.piotroski_score_0_100 is None or fund_snapshot.piotroski_evaluable_criteria < 5:
            # Both consecutive FYs are PIT-visible and fresh (`<= max_age`); fewer than 5 evaluable
            # criteria reflects missing source accounting items rather than PIT unavailability.
            p_err = MissingReason.MISSING_SOURCE_DATA
        else:
            p_err = None
        if p_err is not None or liq_short_reason is not None:
            return _reject([p_err, liq_short_reason])
        return AtomicFactorResult(
            instrument_id,
            factor_code,
            fund_snapshot.piotroski_score_0_100,
            None,
            metadata={"evaluable_criteria": fund_snapshot.piotroski_evaluable_criteria},
        )

    if factor_code == "inv_asset_growth":
        f_err = _check_fund_component_readiness(
            fund_snapshot,
            ages=(fund_snapshot.bs_age_sessions,),
            required_values=(fund_snapshot.total_assets,),
            max_age=max_age,
            prior_year_values=(fund_snapshot.total_assets_prev_1y,),
        )
        if f_err is not None or liq_short_reason is not None:
            return _reject([f_err, liq_short_reason])
        assert fund_snapshot.total_assets is not None and fund_snapshot.total_assets_prev_1y is not None
        if fund_snapshot.total_assets_prev_1y <= 0:
            return _reject([MissingReason.INVALID_DENOMINATOR])
        growth = (fund_snapshot.total_assets - fund_snapshot.total_assets_prev_1y) / fund_snapshot.total_assets_prev_1y
        return AtomicFactorResult(instrument_id, factor_code, -growth, None)

    raise KeyError(f"Unhandled factor_code={factor_code!r}")
