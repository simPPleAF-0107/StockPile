"""
StockPile — Phase 1 Stage 1.4 Causal Forward-Return & Residual Return Builder

Separates signal-time corporate actions (`<= t`) strictly from forward realized actions
(`t+1 < ex_date <= t_exit`) per Mandatory Findings 5–6, Owner Decision 2, and Quant H-1/L-A:
- Entry at `open[t+1]` (`skips` missing, suspended, zero-volume, or upper-circuit-locked open).
- Supports primary chained rebalance `open[t+1] -> open[t+h+1]` and `TargetBuilder`-aligned
  `open[t+1] -> close[t+h]` exit modes.
- Chronological cash-accrual wealth formula scaling dividends by splits prior to ex-date
  (handling same-day split+dividend cleanly per `execution.py:180-186`), paired with optional
  reinvested total-return diagnostic (`adjust_ohlcv_clean_slice_as_of(..., mode='total_return')`).
- Explicit delisting handling (`FORCED_DELISTING` close vs `max_exit_wait=10` suspension rollover
  vs `UNRESOLVED_DELISTING` quarantine + pre-halt exposure + separate `-100%` stress scenario).
- Causal beta-hedged residual return `R_resid = R_tot - beta_t * R_bm` using strictly
  `<= t` trailing `[t-251, t]` simple returns (`>= 120` paired observations).
"""
from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

import numpy as np
import pandas as pd

from backend.app.backtesting.types import (
    CorporateActionEvent,
    HistoricalDataset,
    IndexBar,
    PriceBar,
)
from backend.app.data.normalization.corporate_actions import compute_action_ratio
from backend.app.database.models.market_data import CorporateActionType

from .corporate_actions import adjust_ohlcv_clean_slice_as_of

ExitConvention = Literal["next_open_to_next_open", "next_open_to_close"]
ForwardStatus = Literal[
    "OK",
    "FORCED_DELISTING",
    "EXTENDED_SUSPENSION_EXIT",
    "UNRESOLVED_DELISTING",
    "UNRESOLVED_SUSPENSION",
    "QUARANTINED_ACTION",
    "INELIGIBLE_ENTRY",
    "INSUFFICIENT_FUTURE_HORIZON",
    "MISSING_BENCHMARK",
]


@dataclass(frozen=True)
class ForwardReturnObservation:
    """Single instrument-date forward outcome across observed baseline & stress ledger."""

    instrument_id: int
    signal_date: date
    entry_date: date | None
    exit_date: date | None
    horizon_sessions: int
    exit_convention: ExitConvention
    status: ForwardStatus
    return_tot: float | None
    return_reinvested: float | None
    return_resid: float | None
    benchmark_return: float | None
    causal_beta: float | None
    stress_minus_100_return: float | None
    pre_halt_exposure_px: float | None
    actions_applied_count: int


def _bars_dict_to_df(bars: dict[date, PriceBar], max_date: date, include_synthetic: bool) -> pd.DataFrame:
    rows = [
        {
            "instrument_id": b.instrument_id,
            "date": d,
            "open": float(b.open),
            "high": float(b.high),
            "low": float(b.low),
            "close": float(b.close),
            "volume": int(b.volume),
            "is_suspended": bool(b.is_suspended),
            "is_synthetic": bool(b.is_synthetic),
            "source": b.source,
        }
        for d, b in sorted(bars.items())
        if d <= max_date and (include_synthetic or not b.is_synthetic)
    ]
    if not rows:
        return pd.DataFrame(columns=["instrument_id", "date", "open", "high", "low", "close", "volume"])
    return pd.DataFrame(rows)


def compute_causal_beta_as_of(
    dataset: HistoricalDataset,
    instrument_id: int,
    *,
    sessions: list[date],
    idx_t: int,
    include_synthetic: bool,
    window_sessions: int = 252,
    min_paired_obs: int = 120,
) -> float | None:
    """Compute strictly backward `[t-251, t]` simple-return OLS beta vs benchmark (`>= 120` obs)."""
    if idx_t < min_paired_obs:
        return None
    date_t = sessions[idx_t]
    start_idx = max(0, idx_t - window_sessions)
    lookback_start = sessions[start_idx]

    raw_bars = dataset.bars_by_instrument.get(instrument_id, {})
    actions = dataset.corporate_actions_by_instrument.get(instrument_id, ())
    raw_df = _bars_dict_to_df(raw_bars, date_t, include_synthetic=include_synthetic)
    if len(raw_df) < min_paired_obs + 1:
        return None

    clean_res = adjust_ohlcv_clean_slice_as_of(
        raw_df,
        actions,
        evaluation_date=date_t,
        mode="total_return",
        include_synthetic=include_synthetic,
        lookback_bars_needed=min_paired_obs + 1,
        lookback_start_date=lookback_start,
        forward_exit_date=None,
    )
    if clean_res.quarantined_window or len(clean_res.adjusted_df) < min_paired_obs + 1:
        return None

    adj = clean_res.adjusted_df
    adj_dates = adj["date"].tolist()
    adj_closes = adj["close"].astype(float).tolist()
    eq_map: dict[date, float] = {d: c for d, c in zip(adj_dates, adj_closes)}

    bm_map: dict[date, IndexBar] = {
        d: b
        for d, b in dataset.benchmark_bars.items()
        if lookback_start <= d <= date_t and (include_synthetic or not b.is_synthetic)
    }

    r_eq: list[float] = []
    r_bm: list[float] = []
    window_dates = sessions[start_idx : idx_t + 1]
    for i in range(1, len(window_dates)):
        d_prev = window_dates[i - 1]
        d_cur = window_dates[i]
        p0, p1 = eq_map.get(d_prev), eq_map.get(d_cur)
        b0, b1 = bm_map.get(d_prev), bm_map.get(d_cur)
        if p0 is None or p1 is None or b0 is None or b1 is None:
            continue
        if p0 <= 0 or p1 <= 0 or float(b0.close) <= 0 or float(b1.close) <= 0:
            continue
        bar_cur = raw_bars.get(d_cur)
        if bar_cur is None or bar_cur.is_suspended:
            continue
        r_eq.append((p1 / p0) - 1.0)
        r_bm.append((float(b1.close) / float(b0.close)) - 1.0)

    if len(r_eq) < min_paired_obs:
        return None

    x = np.asarray(r_bm, dtype=np.float64)
    y = np.asarray(r_eq, dtype=np.float64)
    var_x = float(np.var(x, ddof=1))
    if not math.isfinite(var_x) or var_x <= 1e-14:
        return None
    cov_xy = float(np.cov(y, x, ddof=1)[0, 1])
    if not math.isfinite(cov_xy):
        return None
    return cov_xy / var_x


def _compute_cash_accrual_wealth_return(
    *,
    entry_raw_open: Decimal,
    exit_raw_price: Decimal,
    entry_date: date,
    actual_exit_date: date,
    actions: list[CorporateActionEvent],
) -> tuple[float, int]:
    """Exact chronological wealth ratio preserving split-before-dividend & same-day ordering."""
    # Actions strictly after entry_date up to actual_exit_date inclusive:
    # buying at open[entry_date] excludes ex_date == entry_date.
    actions_in_hold = [
        a for a in actions if entry_date < a.ex_date <= actual_exit_date
    ]
    by_date: dict[date, list[CorporateActionEvent]] = {}
    for act in actions_in_hold:
        by_date.setdefault(act.ex_date, []).append(act)

    shares = Decimal("1")
    cash_dividends = Decimal("0")
    applied = 0

    for ex_d in sorted(by_date.keys()):
        day_acts = by_date[ex_d]
        # Same-day dividend accrues on pre-split share count per execution.py:180-186
        for act in day_acts:
            if act.action_type == CorporateActionType.DIVIDEND.value and act.cash_amount is not None:
                cash_dividends += shares * Decimal(act.cash_amount)
                applied += 1
        for act in day_acts:
            if act.action_type in (CorporateActionType.SPLIT.value, CorporateActionType.BONUS.value):
                ratio = compute_action_ratio(act.ratio_numerator, act.ratio_denominator)
                shares *= ratio
                applied += 1

    final_wealth = (shares * exit_raw_price) + cash_dividends
    ret = (final_wealth / entry_raw_open) - Decimal("1")
    return float(ret), applied


def _benchmark_forward_return(
    dataset: HistoricalDataset,
    *,
    entry_date: date,
    exit_date: date,
    exit_convention: ExitConvention,
    include_synthetic: bool,
) -> float | None:
    b_entry = dataset.benchmark_bars.get(entry_date)
    b_exit = dataset.benchmark_bars.get(exit_date)
    if b_entry is None or b_exit is None:
        return None
    if (b_entry.is_synthetic or b_exit.is_synthetic) and not include_synthetic:
        return None
    p0 = float(b_entry.open)
    p1 = float(b_exit.open if exit_convention == "next_open_to_next_open" else b_exit.close)
    if p0 <= 0 or p1 <= 0:
        return None
    return (p1 / p0) - 1.0


def compute_forward_return_for_instrument(
    dataset: HistoricalDataset,
    instrument_id: int,
    *,
    sessions: list[date],
    idx_t: int,
    horizon_sessions: int,
    exit_convention: ExitConvention = "next_open_to_next_open",
    include_synthetic: bool = False,
    max_exit_wait_sessions: int = 10,
    causal_beta: float | None = None,
) -> ForwardReturnObservation:
    """Compute strictly causal forward return `[open[t+1], exit]` plus delisting stress scenario."""
    if horizon_sessions < 1:
        raise ValueError(f"horizon_sessions must be >= 1, got {horizon_sessions}")
    date_t = sessions[idx_t]
    idx_entry = idx_t + 1
    idx_exit = (idx_t + horizon_sessions + 1) if exit_convention == "next_open_to_next_open" else (idx_t + horizon_sessions)

    if idx_entry >= len(sessions) or idx_exit >= len(sessions):
        return ForwardReturnObservation(
            instrument_id=instrument_id,
            signal_date=date_t,
            entry_date=sessions[idx_entry] if idx_entry < len(sessions) else None,
            exit_date=None,
            horizon_sessions=horizon_sessions,
            exit_convention=exit_convention,
            status="INSUFFICIENT_FUTURE_HORIZON",
            return_tot=None,
            return_reinvested=None,
            return_resid=None,
            benchmark_return=None,
            causal_beta=causal_beta,
            stress_minus_100_return=None,
            pre_halt_exposure_px=None,
            actions_applied_count=0,
        )

    entry_date = sessions[idx_entry]
    target_exit_date = sessions[idx_exit]
    meta = dataset.instruments.get(instrument_id)
    bars = dataset.bars_by_instrument.get(instrument_id, {})

    def _valid_bar(b: PriceBar | None) -> bool:
        if b is None or (b.is_synthetic and not include_synthetic):
            return False
        return (not b.is_suspended) and b.volume > 0 and b.open > 0 and b.close > 0

    entry_bar = bars.get(entry_date)
    if not _valid_bar(entry_bar):
        return ForwardReturnObservation(
            instrument_id=instrument_id,
            signal_date=date_t,
            entry_date=entry_date,
            exit_date=target_exit_date,
            horizon_sessions=horizon_sessions,
            exit_convention=exit_convention,
            status="INELIGIBLE_ENTRY",
            return_tot=None,
            return_reinvested=None,
            return_resid=None,
            benchmark_return=None,
            causal_beta=causal_beta,
            stress_minus_100_return=None,
            pre_halt_exposure_px=None,
            actions_applied_count=0,
        )
    assert entry_bar is not None
    if entry_bar.upper_circuit is not None and entry_bar.open >= entry_bar.upper_circuit:
        return ForwardReturnObservation(
            instrument_id=instrument_id,
            signal_date=date_t,
            entry_date=entry_date,
            exit_date=target_exit_date,
            horizon_sessions=horizon_sessions,
            exit_convention=exit_convention,
            status="INELIGIBLE_ENTRY",
            return_tot=None,
            return_reinvested=None,
            return_resid=None,
            benchmark_return=None,
            causal_beta=causal_beta,
            stress_minus_100_return=None,
            pre_halt_exposure_px=None,
            actions_applied_count=0,
        )

    if meta is not None and meta.delisted_date is not None and meta.delisted_date < entry_date:
        return ForwardReturnObservation(
            instrument_id=instrument_id,
            signal_date=date_t,
            entry_date=entry_date,
            exit_date=target_exit_date,
            horizon_sessions=horizon_sessions,
            exit_convention=exit_convention,
            status="INELIGIBLE_ENTRY",
            return_tot=None,
            return_reinvested=None,
            return_resid=None,
            benchmark_return=None,
            causal_beta=causal_beta,
            stress_minus_100_return=None,
            pre_halt_exposure_px=None,
            actions_applied_count=0,
        )

    all_actions = [
        a
        for a in dataset.corporate_actions_by_instrument.get(instrument_id, ())
        if include_synthetic or not a.is_synthetic
    ]

    # Check RIGHTS/MERGER crossing `(date_t, target_exit_date]`
    for act in all_actions:
        if (
            act.action_type in (CorporateActionType.RIGHTS.value, CorporateActionType.MERGER.value)
            and date_t < act.ex_date <= target_exit_date
        ):
            return ForwardReturnObservation(
                instrument_id=instrument_id,
                signal_date=date_t,
                entry_date=entry_date,
                exit_date=target_exit_date,
                horizon_sessions=horizon_sessions,
                exit_convention=exit_convention,
                status="QUARANTINED_ACTION",
                return_tot=None,
                return_reinvested=None,
                return_resid=None,
                benchmark_return=None,
                causal_beta=causal_beta,
                stress_minus_100_return=None,
                pre_halt_exposure_px=None,
                actions_applied_count=0,
            )

    actual_exit_date = target_exit_date
    exit_px_decimal: Decimal | None = None
    out_status: ForwardStatus = "OK"

    if meta is not None and meta.delisted_date is not None and entry_date <= meta.delisted_date <= target_exit_date:
        delist_d = meta.delisted_date
        # Final non-suspended positive-volume close after entry_date through delisted_date
        valid_delist_closes = [
            d
            for d, b in bars.items()
            if entry_date < d <= min(delist_d, target_exit_date) and _valid_bar(b)
        ]
        # Require actual session near delisted_date if stock halted significantly early -> unresolved
        latest_valid_d = max(valid_delist_closes) if valid_delist_closes else None
        halted_prior_bars = [
            d
            for d, b in bars.items()
            if (latest_valid_d is None or d > latest_valid_d)
            and d <= delist_d
            and (include_synthetic or not b.is_synthetic)
            and (b.is_suspended or b.volume == 0)
        ]
        missing_gap_before_delist = False
        if latest_valid_d is not None and not halted_prior_bars:
            delist_sess_pos = bisect_right(sessions, delist_d) - 1
            valid_sess_pos = bisect_right(sessions, latest_valid_d) - 1
            if delist_sess_pos >= 0 and valid_sess_pos >= 0 and (delist_sess_pos - valid_sess_pos) > 5:
                missing_gap_before_delist = True
        if latest_valid_d is None or halted_prior_bars or missing_gap_before_delist:
            return ForwardReturnObservation(
                instrument_id=instrument_id,
                signal_date=date_t,
                entry_date=entry_date,
                exit_date=delist_d,
                horizon_sessions=horizon_sessions,
                exit_convention=exit_convention,
                status="UNRESOLVED_DELISTING",
                return_tot=None,
                return_reinvested=None,
                return_resid=None,
                benchmark_return=None,
                causal_beta=causal_beta,
                stress_minus_100_return=-1.0,
                pre_halt_exposure_px=float(entry_bar.open),
                actions_applied_count=0,
            )
        actual_exit_date = latest_valid_d
        exit_px_decimal = bars[latest_valid_d].close
        out_status = "FORCED_DELISTING"
    else:
        exit_bar = bars.get(target_exit_date)
        if _valid_bar(exit_bar):
            assert exit_bar is not None
            exit_px_decimal = exit_bar.open if exit_convention == "next_open_to_next_open" else exit_bar.close
        else:
            # Roll forward up to max_exit_wait_sessions for ongoing suspension recovery
            found_d: date | None = None
            for step in range(1, max_exit_wait_sessions + 1):
                if idx_exit + step >= len(sessions):
                    break
                cand_d = sessions[idx_exit + step]
                if meta is not None and meta.delisted_date is not None and cand_d > meta.delisted_date:
                    return ForwardReturnObservation(
                        instrument_id=instrument_id,
                        signal_date=date_t,
                        entry_date=entry_date,
                        exit_date=meta.delisted_date,
                        horizon_sessions=horizon_sessions,
                        exit_convention=exit_convention,
                        status="UNRESOLVED_DELISTING",
                        return_tot=None,
                        return_reinvested=None,
                        return_resid=None,
                        benchmark_return=None,
                        causal_beta=causal_beta,
                        stress_minus_100_return=-1.0,
                        pre_halt_exposure_px=float(entry_bar.open),
                        actions_applied_count=0,
                    )
                cand_bar = bars.get(cand_d)
                if _valid_bar(cand_bar):
                    found_d = cand_d
                    assert cand_bar is not None
                    exit_px_decimal = cand_bar.close
                    break

            if found_d is None:
                return ForwardReturnObservation(
                    instrument_id=instrument_id,
                    signal_date=date_t,
                    entry_date=entry_date,
                    exit_date=target_exit_date,
                    horizon_sessions=horizon_sessions,
                    exit_convention=exit_convention,
                    status="UNRESOLVED_SUSPENSION",
                    return_tot=None,
                    return_reinvested=None,
                    return_resid=None,
                    benchmark_return=None,
                    causal_beta=causal_beta,
                    stress_minus_100_return=-1.0,
                    pre_halt_exposure_px=float(entry_bar.open),
                    actions_applied_count=0,
                )
            actual_exit_date = found_d
            out_status = "EXTENDED_SUSPENSION_EXIT"

    assert exit_px_decimal is not None
    # Guard RIGHTS/MERGER between target_exit_date and extended exit
    for act in all_actions:
        if (
            act.action_type in (CorporateActionType.RIGHTS.value, CorporateActionType.MERGER.value)
            and date_t < act.ex_date <= actual_exit_date
        ):
            return ForwardReturnObservation(
                instrument_id=instrument_id,
                signal_date=date_t,
                entry_date=entry_date,
                exit_date=actual_exit_date,
                horizon_sessions=horizon_sessions,
                exit_convention=exit_convention,
                status="QUARANTINED_ACTION",
                return_tot=None,
                return_reinvested=None,
                return_resid=None,
                benchmark_return=None,
                causal_beta=causal_beta,
                stress_minus_100_return=None,
                pre_halt_exposure_px=None,
                actions_applied_count=0,
            )

    r_cash, applied = _compute_cash_accrual_wealth_return(
        entry_raw_open=entry_bar.open,
        exit_raw_price=exit_px_decimal,
        entry_date=entry_date,
        actual_exit_date=actual_exit_date,
        actions=all_actions,
    )

    # Diagnostic reinvested total-return via clean-slice adjust_ohlcv_as_of(..., mode='total_return')
    r_reinvested: float | None = None
    if applied == 0:
        r_reinvested = r_cash
    else:
        prior_dates = [d for d in bars if d < entry_date and (include_synthetic or not bars[d].is_synthetic)]
        win_start = max(prior_dates) if prior_dates else entry_date
        sub_bars = {
            d: b
            for d, b in bars.items()
            if win_start <= d <= actual_exit_date and (include_synthetic or not b.is_synthetic)
        }
        raw_window_df = _bars_dict_to_df(sub_bars, actual_exit_date, include_synthetic=include_synthetic)
        if not raw_window_df.empty:
            tr_slice = adjust_ohlcv_clean_slice_as_of(
                raw_window_df,
                all_actions,
                evaluation_date=actual_exit_date,
                mode="total_return",
                include_synthetic=include_synthetic,
                lookback_bars_needed=2,
                lookback_start_date=entry_date,
                forward_exit_date=actual_exit_date,
            )
            if not tr_slice.quarantined_window:
                tr_df = tr_slice.adjusted_df
                row_in = tr_df.loc[tr_df["date"] == entry_date]
                row_out = tr_df.loc[tr_df["date"] == actual_exit_date]
                if not row_in.empty and not row_out.empty:
                    o_tr = float(row_in["open"].iloc[0])
                    p_tr = float(
                        row_out["open"].iloc[0]
                        if (out_status == "OK" and exit_convention == "next_open_to_next_open")
                        else row_out["close"].iloc[0]
                    )
                    if o_tr > 0 and p_tr > 0:
                        r_reinvested = (p_tr / o_tr) - 1.0

    r_bm = _benchmark_forward_return(
        dataset,
        entry_date=entry_date,
        exit_date=target_exit_date,
        exit_convention=exit_convention,
        include_synthetic=include_synthetic,
    )
    beta_val = causal_beta
    if beta_val is None:
        beta_val = compute_causal_beta_as_of(
            dataset,
            instrument_id,
            sessions=sessions,
            idx_t=idx_t,
            include_synthetic=include_synthetic,
        )
    r_resid: float | None = (
        (r_cash - (beta_val * r_bm))
        if (beta_val is not None and r_bm is not None and math.isfinite(beta_val) and math.isfinite(r_bm))
        else None
    )

    return ForwardReturnObservation(
        instrument_id=instrument_id,
        signal_date=date_t,
        entry_date=entry_date,
        exit_date=actual_exit_date,
        horizon_sessions=horizon_sessions,
        exit_convention=exit_convention,
        status=out_status,
        return_tot=r_cash,
        return_reinvested=r_reinvested,
        return_resid=r_resid,
        benchmark_return=r_bm,
        causal_beta=beta_val,
        stress_minus_100_return=None,
        pre_halt_exposure_px=None,
        actions_applied_count=applied,
    )
