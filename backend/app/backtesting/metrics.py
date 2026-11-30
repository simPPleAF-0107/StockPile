"""
StockPile — Stage 1.3 Backtest Performance & Risk Metrics

Aligns backtest metrics strictly with Stage 0.3 `RiskEngine` statistical definitions:
- Sample volatility (`ddof=1`) & Sharpe (`ddof=1`)
- Full-sample LPM2 Sortino
- Initial-capital-anchored (`W_0`) drawdown
- Calendar-day CAGR (suppressed for `< 30` calendar days)
- Benchmark CAGR, OLS Beta (`n >= 20`), and annualized Jensen's Alpha
- Historical 95%/99% VaR & 95% CVaR (`n >= 20`)
- Closed-trade statistics strictly excluding `OPEN_AT_END` lots
- Zero `NaN`/`Inf` JSON serialization (returns `None` + explicit warning)
"""
from __future__ import annotations

import math
from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd

from .types import EquityPointRecord, ExitReason, FIFOTradeRecord


def _finite_or_none(val: float | None, decimals: int | None = None) -> float | None:
    if val is None or isinstance(val, bool) or not math.isfinite(val):
        return None
    return round(float(val), decimals) if decimals is not None else float(val)


def compute_backtest_metrics(
    *,
    equity_curve: list[EquityPointRecord],
    trades: list[FIFOTradeRecord],
    initial_capital: Decimal,
    risk_free_rate: float = 0.06,
    total_charges: Decimal = Decimal("0.000000"),
    total_slippage: Decimal = Decimal("0.000000"),
    total_dividends: Decimal = Decimal("0.00"),
    total_turnover: Decimal = Decimal("0.00"),
) -> tuple[dict[str, Any], list[str]]:
    """Compute unified RiskEngine-compatible metrics from equity curve and FIFO trades."""
    warnings: list[str] = []
    init_cap = float(initial_capital)

    closed_trades = [
        t for t in trades if t.exit_reason != ExitReason.OPEN_AT_END.value and t.pnl is not None
    ]
    open_trades = [t for t in trades if t.exit_reason == ExitReason.OPEN_AT_END.value]
    closed_pnls = [float(t.pnl) for t in closed_trades if t.pnl is not None]

    wins = [p for p in closed_pnls if p > 0]
    losses = [p for p in closed_pnls if p < 0]
    win_rate = _finite_or_none(len(wins) / len(closed_pnls), 4) if closed_pnls else None
    avg_win = _finite_or_none(sum(wins) / len(wins), 2) if wins else None
    avg_loss = _finite_or_none(sum(losses) / len(losses), 2) if losses else None

    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    profit_factor: float | None
    if not closed_pnls:
        profit_factor = None
        warnings.append("Closed-trade metrics undefined: zero closed trades")
    elif gross_loss == 0.0:
        profit_factor = None if gross_profit > 0.0 else 0.0
        if gross_profit > 0.0:
            warnings.append("profit_factor undefined (set to null): zero losing closed trades")
    else:
        profit_factor = _finite_or_none(gross_profit / gross_loss, 2)

    if not equity_curve or init_cap <= 0.0:
        warnings.append("Empty equity curve or invalid initial capital; performance metrics omitted")
        return {
            "total_return": None,
            "cagr": None,
            "volatility": None,
            "sharpe_ratio": None,
            "sortino_ratio": None,
            "max_drawdown": None,
            "current_drawdown": None,
            "calmar_ratio": None,
            "var_95": None,
            "var_99": None,
            "cvar_95": None,
            "var_95_inr": None,
            "var_99_inr": None,
            "cvar_95_inr": None,
            "benchmark_return": None,
            "benchmark_cagr": None,
            "active_cagr_spread": None,
            "beta_vs_nifty": None,
            "alpha": None,
            "win_rate": win_rate,
            "avg_win": avg_win,
            "avg_loss": avg_loss,
            "profit_factor": profit_factor,
            "total_trades": len(closed_trades),
            "open_positions_count": len(open_trades),
            "turnover": None,
            "cumulative_turnover": None,
            "exposure_pct": None,
            "avg_cash_pct": None,
            "total_charges": float(total_charges),
            "total_slippage": float(total_slippage),
            "total_dividends": float(total_dividends),
            "total_charges_pct_of_capital": round(float(total_charges) / init_cap * 100.0, 4) if init_cap > 0 else None,
            "total_slippage_pct_of_capital": round(float(total_slippage) / init_cap * 100.0, 4) if init_cap > 0 else None,
        }, warnings

    nav_vals = np.array([float(pt.portfolio_value) for pt in equity_curve], dtype=float)
    final_nav = float(nav_vals[-1])
    total_return = _finite_or_none((final_nav / init_cap) - 1.0, 4)

    # Initial-capital-anchored drawdown (W_0 = initial_capital) matching RiskEngine
    wealth = np.concatenate(([init_cap], nav_vals))
    peaks = np.maximum.accumulate(wealth)
    drawdowns = np.where(peaks > 0, (wealth - peaks) / peaks, 0.0)
    max_drawdown = _finite_or_none(float(drawdowns.min()), 4)
    current_drawdown = _finite_or_none(float(drawdowns[-1]), 4)

    calendar_days = (equity_curve[-1].trading_date - equity_curve[0].trading_date).days
    years_cal = calendar_days / 365.25 if calendar_days > 0 else 0.0
    cagr: float | None = None
    if calendar_days < 30:
        warnings.append("CAGR omitted (set to null): backtest span < 30 calendar days")
    elif final_nav <= 0.0:
        warnings.append("CAGR omitted (set to null): final portfolio value <= 0")
    else:
        cagr = _finite_or_none((final_nav / init_cap) ** (365.25 / calendar_days) - 1.0, 4)

    calmar_ratio: float | None = None
    if cagr is not None and max_drawdown is not None and max_drawdown < 0.0:
        calmar_ratio = _finite_or_none(cagr / abs(max_drawdown), 2)

    # Daily close-to-close portfolio returns (N sessions -> N-1 aligned returns)
    ret_dates: list[Any] = []
    ret_vals: list[float] = []
    for idx in range(1, len(equity_curve)):
        prev_v = float(equity_curve[idx - 1].portfolio_value)
        cur_v = float(equity_curve[idx].portfolio_value)
        if prev_v > 0.0 and math.isfinite(prev_v) and math.isfinite(cur_v):
            ret_dates.append(equity_curve[idx].trading_date)
            ret_vals.append(cur_v / prev_v - 1.0)

    port_returns = pd.Series(ret_vals, index=pd.Index(ret_dates), dtype=float)
    n_obs = len(port_returns)

    volatility: float | None = None
    sharpe_ratio: float | None = None
    sortino_ratio: float | None = None
    if n_obs >= 2:
        p_arr = port_returns.to_numpy(dtype=float)
        volatility = _finite_or_none(float(np.std(p_arr, ddof=1) * np.sqrt(252.0)), 4)

        daily_rf = risk_free_rate / 252.0
        excess = p_arr - daily_rf
        ex_std = float(np.std(excess, ddof=1))
        if ex_std > 0.0 and math.isfinite(ex_std):
            sharpe_ratio = _finite_or_none(float(np.mean(excess) / ex_std * np.sqrt(252.0)), 2)
        else:
            warnings.append("Sharpe ratio undefined (set to null): zero excess return variance")

        downside_sq = np.minimum(0.0, excess) ** 2
        dd_daily = float(np.sqrt(np.mean(downside_sq)))
        if dd_daily > 0.0 and math.isfinite(dd_daily):
            sortino_ratio = _finite_or_none(float(np.mean(excess) / dd_daily * np.sqrt(252.0)), 2)
        else:
            warnings.append("Sortino ratio undefined (set to null): zero downside deviation")
    else:
        warnings.append("Fewer than 2 return observations; volatility/Sharpe/Sortino omitted")

    var_95: float | None = None
    var_99: float | None = None
    cvar_95: float | None = None
    var_95_inr: float | None = None
    var_99_inr: float | None = None
    cvar_95_inr: float | None = None
    if n_obs >= 20:
        p_arr = port_returns.to_numpy(dtype=float)
        q5 = float(np.percentile(p_arr, 5))
        q1 = float(np.percentile(p_arr, 1))
        var_95 = _finite_or_none(q5, 6)
        var_99 = _finite_or_none(q1, 6)
        var_95_inr = _finite_or_none(q5 * final_nav, 2)
        var_99_inr = _finite_or_none(q1 * final_nav, 2)
        tail = p_arr[p_arr <= q5]
        if len(tail) > 0:
            cvar_val = float(np.mean(tail))
            cvar_95 = _finite_or_none(cvar_val, 6)
            cvar_95_inr = _finite_or_none(cvar_val * final_nav, 2)
    else:
        warnings.append("Fewer than 20 return observations; VaR/CVaR omitted")

    # Benchmark alignment & Jensen's Alpha
    bm_points = [
        (pt.trading_date, float(pt.benchmark_value))
        for pt in equity_curve
        if pt.benchmark_value is not None and float(pt.benchmark_value) > 0.0
    ]
    benchmark_return: float | None = None
    benchmark_cagr: float | None = None
    active_cagr_spread: float | None = None
    beta_vs_nifty: float | None = None
    alpha: float | None = None

    if len(bm_points) >= 2:
        b_first_d, b_first_v = bm_points[0]
        b_last_d, b_last_v = bm_points[-1]
        benchmark_return = _finite_or_none(b_last_v / b_first_v - 1.0, 4)
        bm_days = (b_last_d - b_first_d).days
        if bm_days >= 30:
            benchmark_cagr = _finite_or_none((b_last_v / b_first_v) ** (365.25 / bm_days) - 1.0, 4)
        if cagr is not None and benchmark_cagr is not None:
            active_cagr_spread = _finite_or_none(cagr - benchmark_cagr, 4)

        bm_series = pd.Series(
            [v for _, v in bm_points],
            index=pd.Index([d for d, _ in bm_points]),
            dtype=float,
        )
        # Reindex onto observed simulation dates first so interior benchmark gaps do not yield multi-day returns
        bm_aligned = bm_series.reindex([pt.trading_date for pt in equity_curve])
        bm_returns = bm_aligned.pct_change(fill_method=None).dropna()
        aligned = pd.DataFrame({"port": port_returns, "bench": bm_returns}).dropna()
        if len(aligned) >= 20:
            cov = np.cov(aligned["port"].to_numpy(dtype=float), aligned["bench"].to_numpy(dtype=float), ddof=1)
            if cov[1, 1] > 0.0 and math.isfinite(cov[0, 1]) and math.isfinite(cov[1, 1]):
                raw_beta = float(cov[0, 1] / cov[1, 1])
                beta_vs_nifty = _finite_or_none(raw_beta, 2)
                daily_rf = risk_free_rate / 252.0
                mean_p = float(aligned["port"].mean())
                mean_b = float(aligned["bench"].mean())
                jensen_daily = (mean_p - daily_rf) - raw_beta * (mean_b - daily_rf)
                alpha = _finite_or_none(jensen_daily * 252.0, 4)
        else:
            warnings.append("Fewer than 20 paired benchmark observations; Beta and Jensen Alpha omitted")

        if total_dividends > Decimal("0.00"):
            warnings.append(
                "PRI_VS_TRI_NOTE: Benchmark index uses price return (PRI) excluding dividends, "
                "whereas portfolio returns include cash dividends"
            )
    else:
        warnings.append("Benchmark series missing or < 2 observations; benchmark metrics omitted")

    # Exposure, cash %, and turnover
    valid_nav_pts = [pt for pt in equity_curve if float(pt.portfolio_value) > 0.0]
    exposure_pct = (
        _finite_or_none(
            sum(float(pt.invested_value) / float(pt.portfolio_value) * 100.0 for pt in valid_nav_pts)
            / len(valid_nav_pts),
            2,
        )
        if valid_nav_pts
        else None
    )
    avg_cash_pct = (
        _finite_or_none(
            sum(float(pt.cash_balance) / float(pt.portfolio_value) * 100.0 for pt in valid_nav_pts)
            / len(valid_nav_pts),
            2,
        )
        if valid_nav_pts
        else None
    )

    mean_nav = float(np.mean(nav_vals)) if len(nav_vals) > 0 else 0.0
    cum_turnover = (
        _finite_or_none(float(total_turnover) / mean_nav, 4) if mean_nav > 0.0 else None
    )
    ann_turnover = (
        _finite_or_none((0.5 * float(total_turnover)) / (mean_nav * years_cal), 4)
        if mean_nav > 0.0 and years_cal > 0.0
        else None
    )

    return {
        "total_return": total_return,
        "cagr": cagr,
        "volatility": volatility,
        "sharpe_ratio": sharpe_ratio,
        "sortino_ratio": sortino_ratio,
        "max_drawdown": max_drawdown,
        "current_drawdown": current_drawdown,
        "calmar_ratio": calmar_ratio,
        "var_95": var_95,
        "var_99": var_99,
        "cvar_95": cvar_95,
        "var_95_inr": var_95_inr,
        "var_99_inr": var_99_inr,
        "cvar_95_inr": cvar_95_inr,
        "benchmark_return": benchmark_return,
        "benchmark_cagr": benchmark_cagr,
        "active_cagr_spread": active_cagr_spread,
        "beta_vs_nifty": beta_vs_nifty,
        "alpha": alpha,
        "win_rate": win_rate,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "profit_factor": profit_factor,
        "total_trades": len(closed_trades),
        "open_positions_count": len(open_trades),
        "turnover": ann_turnover,
        "cumulative_turnover": cum_turnover,
        "exposure_pct": exposure_pct,
        "avg_cash_pct": avg_cash_pct,
        "total_charges": round(float(total_charges), 6),
        "total_slippage": round(float(total_slippage), 6),
        "total_dividends": round(float(total_dividends), 2),
        "total_charges_pct_of_capital": _finite_or_none(float(total_charges) / init_cap * 100.0, 4),
        "total_slippage_pct_of_capital": _finite_or_none(float(total_slippage) / init_cap * 100.0, 4),
    }, warnings
