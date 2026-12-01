"""
StockPile — Phase 1 Stage 1.4 Causal Regime Tagger & Continuous-Series Regime HAC Analysis

Implements Owner Decision 2 & WS1 Sec 7.4:
- Strictly causal & lagged market regime classification using only benchmark closes `<= t - lag`.
- `UNKNOWN` warmup window cleanly excluded without breaking calendar continuity.
- Continuous-series OLS dummy regression (`y_t = sum_r beta_r D_{r,t} + u_t`) with matrix
  Fejér `1/T` Bartlett score HAC (`eigvalsh >= 0` PSD guarantee).
- Never slices discontinuous sub-series before HAC calculation.
- Suppresses statistical inference (`p=None, t=None`) whenever `T_indep,r < 3`.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

import numpy as np
from scipy.stats import t as student_t

from backend.app.backtesting.types import IndexBar, PriceBar

from .stats import compute_bartlett_bandwidth

RegimeLabel = Literal[
    "UNKNOWN",
    "BULL_LOW_VOL",
    "BULL_HIGH_VOL",
    "BEAR_LOW_VOL",
    "BEAR_HIGH_VOL",
]


@dataclass(frozen=True)
class CausalRegimeSeries:
    """Strictly causal market regime tags mapped onto ordered trading dates."""

    dates: tuple[date, ...]
    regimes: dict[date, RegimeLabel]
    warmup_excluded_count: int
    lag_sessions: int
    trend_window: int
    vol_window: int
    vol_baseline_window: int
    benchmark_return_type: str = "PRI"


def label_causal_market_regimes(
    benchmark_bars: dict[date, IndexBar] | dict[date, PriceBar],
    ordered_dates: Sequence[date],
    *,
    include_synthetic: bool = True,
    lag_sessions: int = 1,
    trend_window: int = 126,
    vol_window: int = 20,
    vol_baseline_window: int = 252,
    min_vol_baseline_obs: int = 60,
    high_vol_quantile: float = 0.65,
    benchmark_return_type: str = "PRI",
) -> CausalRegimeSeries:
    """Tag each date strictly from benchmark closes available through `t - lag_sessions`."""
    if lag_sessions < 0:
        raise ValueError(f"lag_sessions must be >= 0, got {lag_sessions}")
    if trend_window < 10 or vol_window < 5 or vol_baseline_window < min_vol_baseline_obs:
        raise ValueError("Invalid causal regime lookback windows")

    valid_bench_dates = sorted(
        d
        for d, b in benchmark_bars.items()
        if (include_synthetic or not b.is_synthetic)
        and not getattr(b, "is_suspended", False)
        and float(b.close) > 0.0
        and math.isfinite(float(b.close))
    )
    date_to_pos = {d: i for i, d in enumerate(valid_bench_dates)}
    closes = np.asarray([float(benchmark_bars[d].close) for d in valid_bench_dates], dtype=np.float64)
    if closes.size >= 2:
        daily_rets = (closes[1:] / closes[:-1]) - 1.0
    else:
        daily_rets = np.asarray([], dtype=np.float64)

    regimes: dict[date, RegimeLabel] = {}
    unknown_count = 0

    for d_eval in ordered_dates:
        # Strict causal cutoff strictly <= d_eval minus lag_sessions
        # Find position of d_eval or latest benchmark bar < d_eval
        pos = date_to_pos.get(d_eval)
        if pos is None:
            # Find latest available benchmark bar strictly <= d_eval
            pos = bisect_right(valid_bench_dates, d_eval) - 1
        obs_pos = pos - lag_sessions
        if obs_pos < max(trend_window - 1, vol_window + min_vol_baseline_obs):
            regimes[d_eval] = "UNKNOWN"
            unknown_count += 1
            continue

        c_now = closes[obs_pos]
        sma_trend = float(np.mean(closes[obs_pos - trend_window + 1 : obs_pos + 1]))
        is_bull = c_now >= sma_trend

        # Realized vol strictly ending at obs_pos (`daily_rets[obs_pos - 1]` is r_{obs_pos})
        ret_end = obs_pos  # exclusive slice index in daily_rets (len == closes - 1)
        if ret_end < vol_window + min_vol_baseline_obs:
            regimes[d_eval] = "UNKNOWN"
            unknown_count += 1
            continue

        cur_vol = float(np.std(daily_rets[ret_end - vol_window : ret_end], ddof=1) * math.sqrt(252.0))
        hist_start = max(vol_window, ret_end - vol_baseline_window)
        hist_vols: list[float] = []
        for k in range(hist_start, ret_end):
            w_slice = daily_rets[k - vol_window : k]
            if w_slice.size == vol_window:
                hist_vols.append(float(np.std(w_slice, ddof=1) * math.sqrt(252.0)))

        if len(hist_vols) < min_vol_baseline_obs:
            regimes[d_eval] = "UNKNOWN"
            unknown_count += 1
            continue

        thresh = float(np.quantile(np.asarray(hist_vols, dtype=np.float64), high_vol_quantile))
        is_high_vol = cur_vol > thresh

        if is_bull:
            regimes[d_eval] = "BULL_HIGH_VOL" if is_high_vol else "BULL_LOW_VOL"
        else:
            regimes[d_eval] = "BEAR_HIGH_VOL" if is_high_vol else "BEAR_LOW_VOL"

    return CausalRegimeSeries(
        dates=tuple(ordered_dates),
        regimes=regimes,
        warmup_excluded_count=unknown_count,
        lag_sessions=lag_sessions,
        trend_window=trend_window,
        vol_window=vol_window,
        vol_baseline_window=vol_baseline_window,
        benchmark_return_type=benchmark_return_type,
    )


@dataclass(frozen=True)
class RegimeCoefficientStats:
    """Inferential statistics for one economic regime from continuous-series dummy OLS + HAC."""

    regime: str
    n_obs: int
    t_indep: int
    mean_ic: float | None
    se_hac: float | None
    t_stat_hac: float | None
    p_value_hac: float | None
    status: Literal["OK", "SUPPRESSED_LOW_REGIME_N", "ZERO_VARIANCE"]
    df_effective: float | None = None


@dataclass(frozen=True)
class RegimeContrastStats:
    """Linear contrast test `(regime_a - regime_b)` using continuous-series HAC covariance."""

    regime_a: str
    regime_b: str
    diff_mean_ic: float | None
    se_hac: float | None
    t_stat_hac: float | None
    p_value_hac: float | None
    status: Literal["OK", "SUPPRESSED_LOW_REGIME_N"]


@dataclass(frozen=True)
class RegimeHACAnalysisResult:
    """Complete continuous-series lagged regime-dummy OLS + multivariate Bartlett HAC output."""

    horizon_sessions: int
    t_obs: int
    t_grid_total: int
    t_grid_post_warmup: int
    missing_fraction_post_warmup: float
    bandwidth_q: int
    df_effective: float | None
    matrix_min_eigenvalue: float | None
    coefficients: dict[str, RegimeCoefficientStats]
    contrasts: tuple[RegimeContrastStats, ...]
    status: Literal["OK", "UNDERPOWERED"]
    warnings: tuple[str, ...] = ()


def _greedy_non_overlapping_count(grid_indices: Sequence[int], min_gap: int) -> int:
    """Count greedy spaced non-overlapping occurrences separated by >= `min_gap` calendar indices."""
    if not grid_indices:
        return 0
    step = max(1, int(min_gap))
    cnt = 0
    last_idx = -step - 1
    for idx in sorted(grid_indices):
        if idx - last_idx >= step:
            cnt += 1
            last_idx = idx
    return cnt


def evaluate_regime_dummy_hac(
    ordered_dates: Sequence[date],
    ic_series: Sequence[float | None],
    regime_map: dict[date, RegimeLabel],
    *,
    horizon_sessions: int = 20,
    min_regime_t_indep: int = 3,
    max_post_warmup_missing: float = 0.10,
) -> RegimeHACAnalysisResult:
    """Estimate `IC_t = sum_r beta_r D_{r,t} + u_t` across continuous ordered dates with PSD score HAC."""
    if len(ordered_dates) != len(ic_series):
        raise ValueError("ordered_dates and ic_series must have identical length")
    if horizon_sessions < 1:
        raise ValueError(f"horizon_sessions must be >= 1, got {horizon_sessions}")

    t_total = len(ordered_dates)
    warnings: list[str] = []

    post_warmup_indices = [
        i for i, d in enumerate(ordered_dates) if regime_map.get(d, "UNKNOWN") != "UNKNOWN"
    ]
    t_post = len(post_warmup_indices)
    if t_post == 0:
        return RegimeHACAnalysisResult(
            horizon_sessions=horizon_sessions,
            t_obs=0,
            t_grid_total=t_total,
            t_grid_post_warmup=0,
            missing_fraction_post_warmup=1.0,
            bandwidth_q=0,
            df_effective=None,
            matrix_min_eigenvalue=None,
            coefficients={},
            contrasts=(),
            status="UNDERPOWERED",
            warnings=("NO_POST_WARMUP_REGIME_DATES",),
        )

    valid_grid_positions: list[int] = []
    valid_y: list[float] = []
    valid_regimes: list[str] = []

    for i in post_warmup_indices:
        val = ic_series[i]
        if val is not None and not isinstance(val, bool) and math.isfinite(float(val)):
            valid_grid_positions.append(i)
            valid_y.append(float(val))
            valid_regimes.append(regime_map[ordered_dates[i]])

    t_obs = len(valid_y)
    missing_frac = float(t_post - t_obs) / float(t_post)
    if t_obs == 0:
        return RegimeHACAnalysisResult(
            horizon_sessions=horizon_sessions,
            t_obs=0,
            t_grid_total=t_total,
            t_grid_post_warmup=t_post,
            missing_fraction_post_warmup=1.0,
            bandwidth_q=0,
            df_effective=None,
            matrix_min_eigenvalue=None,
            coefficients={},
            contrasts=(),
            status="UNDERPOWERED",
            warnings=("ALL_POST_WARMUP_ICS_MISSING",),
        )

    if missing_frac > max_post_warmup_missing:
        warnings.append(f"POST_WARMUP_MISSING_EXCEEDS_LIMIT:{missing_frac:.3f}>{max_post_warmup_missing:.2f}")

    # Present regimes sorted canonically
    present_regimes = sorted(set(valid_regimes))
    reg_to_col = {r: k for k, r in enumerate(present_regimes)}
    k_dim = len(present_regimes)

    y_vec = np.asarray(valid_y, dtype=np.float64)
    x_mat = np.zeros((t_obs, k_dim), dtype=np.float64)
    grid_idx_by_reg: dict[str, list[int]] = {r: [] for r in present_regimes}
    for row_i, (g_idx, reg) in enumerate(zip(valid_grid_positions, valid_regimes, strict=True)):
        x_mat[row_i, reg_to_col[reg]] = 1.0
        grid_idx_by_reg[reg].append(g_idx)

    # Full-rank orthogonal dummy OLS: beta_hat[k] equals mean IC within regime k
    xtx = x_mat.T @ x_mat
    xtx_inv = np.linalg.inv(xtx)
    beta_hat = xtx_inv @ (x_mat.T @ y_vec)
    resid = y_vec - (x_mat @ beta_hat)

    # Embed scores g_t = X_t * u_t strictly on original calendar grid {0..t_total-1} so gaps stay anchored
    score_grid = np.zeros((t_total, k_dim), dtype=np.float64)
    for row_i, g_idx in enumerate(valid_grid_positions):
        score_grid[g_idx, :] = x_mat[row_i, :] * resid[row_i]

    q = compute_bartlett_bandwidth(t_obs, horizon_sessions)
    gamma0 = (score_grid.T @ score_grid) / float(t_obs)
    s_hac = gamma0.copy()
    for lag in range(1, q + 1):
        if lag >= t_total:
            break
        weight = 1.0 - (float(lag) / float(q + 1))
        gamma_j = (score_grid[lag:].T @ score_grid[:-lag]) / float(t_obs)
        s_hac += weight * (gamma_j + gamma_j.T)

    s_hac = 0.5 * (s_hac + s_hac.T)
    cov_beta = float(t_obs) * (xtx_inv @ s_hac @ xtx_inv)
    cov_beta = 0.5 * (cov_beta + cov_beta.T)
    min_eig = float(np.min(np.linalg.eigvalsh(cov_beta)))

    # Per-regime conservative Student-t degrees of freedom per WS1 Sec 7.4:
    # df_r = max(2, min(T_eff_r - 1, T_indep_r - 1)) where T_eff_r = min(N_r, max(2, N_r / VIF_r))
    diag_naive = np.diag(np.linalg.inv(xtx) * max(1e-16, float(np.var(resid, ddof=1) if t_obs > k_dim else 1e-16)))
    diag_hac = np.diag(cov_beta)
    df_by_regime: dict[str, float] = {}
    coefficients: dict[str, RegimeCoefficientStats] = {}
    unsuppressed: list[str] = []
    for col, reg in enumerate(present_regimes):
        n_r = int(len(grid_idx_by_reg[reg]))
        t_indep_r = _greedy_non_overlapping_count(grid_idx_by_reg[reg], horizon_sessions)
        vif_r = (
            max(1.0, float(diag_hac[col] / diag_naive[col]))
            if diag_naive[col] > 1e-16
            else 1.0
        )
        t_eff_r = min(float(n_r), max(2.0, float(n_r) / vif_r))
        df_r = max(2.0, min(t_eff_r - 1.0, float(t_indep_r - 1)))
        df_by_regime[reg] = df_r
        mean_r = float(beta_hat[col])
        var_r = float(cov_beta[col, col])
        if t_indep_r < min_regime_t_indep:
            coefficients[reg] = RegimeCoefficientStats(
                regime=reg,
                n_obs=n_r,
                t_indep=t_indep_r,
                mean_ic=mean_r,
                se_hac=math.sqrt(max(0.0, var_r)),
                t_stat_hac=None,
                p_value_hac=None,
                status="SUPPRESSED_LOW_REGIME_N",
                df_effective=df_r,
            )
            warnings.append(f"SUPPRESSED_REGIME_N:{reg}:t_indep={t_indep_r}<{min_regime_t_indep}")
        elif var_r <= 1e-16:
            coefficients[reg] = RegimeCoefficientStats(
                regime=reg,
                n_obs=n_r,
                t_indep=t_indep_r,
                mean_ic=mean_r,
                se_hac=0.0,
                t_stat_hac=None,
                p_value_hac=None,
                status="ZERO_VARIANCE",
                df_effective=df_r,
            )
        else:
            se_r = math.sqrt(var_r)
            t_r = mean_r / se_r
            p_r = float(2.0 * student_t.sf(abs(t_r), df=df_r))
            coefficients[reg] = RegimeCoefficientStats(
                regime=reg,
                n_obs=n_r,
                t_indep=t_indep_r,
                mean_ic=mean_r,
                se_hac=se_r,
                t_stat_hac=t_r,
                p_value_hac=p_r,
                status="OK",
                df_effective=df_r,
            )
            unsuppressed.append(reg)

    ok_dfs = [df_by_regime[r] for r in unsuppressed]
    df_eff = min(ok_dfs) if ok_dfs else (min(df_by_regime.values()) if df_by_regime else None)

    contrasts: list[RegimeContrastStats] = []
    for i in range(len(present_regimes)):
        for j in range(i + 1, len(present_regimes)):
            ra, rb = present_regimes[i], present_regimes[j]
            diff = float(beta_hat[i] - beta_hat[j])
            c_vec = np.zeros(k_dim, dtype=np.float64)
            c_vec[i] = 1.0
            c_vec[j] = -1.0
            var_c = float(c_vec.T @ cov_beta @ c_vec)
            se_c = math.sqrt(max(0.0, var_c))
            if (
                coefficients[ra].status != "OK"
                or coefficients[rb].status != "OK"
                or se_c <= 1e-15
            ):
                contrasts.append(
                    RegimeContrastStats(
                        regime_a=ra,
                        regime_b=rb,
                        diff_mean_ic=diff,
                        se_hac=se_c,
                        t_stat_hac=None,
                        p_value_hac=None,
                        status="SUPPRESSED_LOW_REGIME_N",
                    )
                )
            else:
                df_c = max(2.0, min(df_by_regime[ra], df_by_regime[rb]))
                t_c = diff / se_c
                p_c = float(2.0 * student_t.sf(abs(t_c), df=df_c))
                contrasts.append(
                    RegimeContrastStats(
                        regime_a=ra,
                        regime_b=rb,
                        diff_mean_ic=diff,
                        se_hac=se_c,
                        t_stat_hac=t_c,
                        p_value_hac=p_c,
                        status="OK",
                    )
                )

    t_indep_total = _greedy_non_overlapping_count(valid_grid_positions, horizon_sessions)
    if t_indep_total < 12:
        warnings.append(f"LOW_TOTAL_INDEP_PERIODS:{t_indep_total}<12")
    if q > 0 and (float(t_obs) / float(q)) < 5.0:
        warnings.append(f"LOW_T_OVER_Q:{t_obs / max(1, q):.2f}<5.0")

    top_status: Literal["OK", "UNDERPOWERED"] = (
        "UNDERPOWERED"
        if missing_frac > max_post_warmup_missing
        or t_obs < 12
        or t_indep_total < 12
        or (q > 0 and (float(t_obs) / float(q)) < 5.0)
        else "OK"
    )
    return RegimeHACAnalysisResult(
        horizon_sessions=horizon_sessions,
        t_obs=t_obs,
        t_grid_total=t_total,
        t_grid_post_warmup=t_post,
        missing_fraction_post_warmup=missing_frac,
        bandwidth_q=q,
        df_effective=df_eff,
        matrix_min_eigenvalue=min_eig,
        coefficients=coefficients,
        contrasts=tuple(contrasts),
        status=top_status,
        warnings=tuple(warnings),
    )
