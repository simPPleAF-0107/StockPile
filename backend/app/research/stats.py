"""
StockPile — Phase 1 Stage 1.4 Research Statistical Validation Engine (Workstream 3)

Implements mathematically verified statistical validation for cross-sectional equity factors:
1. Positive semi-definite `1/T` Bartlett HAC (`q = min(floor(T/3), max(2h, (h-1) + floor(4*(T/100)^(2/9))))`)
   operating on an ordered evaluation grid without naive linear interpolation (`>10%` skipped -> UNDERPOWERED).
2. Non-overlapping `h`-step IC inference (`T_indep >= 12`, `T/q >= 5`), phase-offset stability,
   residual lag-1 autocorrelation checks, `sqrt(252 / h)` annualized ICIR (explicitly rejecting
   naive `sqrt(252)` daily-overlapping ICIR inflation), and conservative `p_cons = max(p_nonov, p_hac_2h)`.
3. Daily Rank IC & multi-horizon IC decay curve extraction with explicit delisting baseline vs
   `-100%` stress-scenario segregation.
4. Jegadeesh-Titman `K`-tranche overlapping quintile portfolio simulation (`K = ceil(h / step)`)
   modeling `1/K` turnover dampening, causal Stage 1.3 `CostSchedule` + `SlippageModel` defaults,
   breakeven bps, and explicit tariff/benchmark disclosures.
5. Tier A Holm-Bonferroni (`M = 5`), Tier B / global Benjamini-Yekutieli FDR preserving ALL
   trials (including failed/underpowered tests), periodic Deflated Sharpe Ratio (DSR) across
   `{1, M_family, M_global}`, and Monte Carlo Type-I size verification.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

import numpy as np
from scipy.stats import false_discovery_control, kurtosis, norm, skew, spearmanr
from scipy.stats import t as student_t

from backend.app.backtesting.costs import CostSchedule
from backend.app.backtesting.types import CostConfig, HistoricalDataset, SlippageConfig

from .forward_returns import ForwardReturnObservation, compute_forward_return_for_instrument
from .panel import DelistingExposureSummary, PITPanel

EULER_MASCHERONI = 0.5772156649015329
COST_ASSUMPTION_NOTICE = (
    "COST_ASSUMPTION_NOTICE: Research costs use configurable Indian equity delivery assumptions "
    "(is_verified_exchange_tariff=False; symmetric 0.10% STT, 0.00307% exch, 0.0001% SEBI, "
    "18% GST on brokerage+exch+SEBI, 0.015% buy stamp duty). Verify against live broker/exchange "
    "tariff circulars prior to any non-paper deployment."
)
PRI_VS_TRI_NOTE = (
    "PRI_VS_TRI_NOTE: Synthetic/local benchmark series is Price Return (PRI) while stock forward "
    "returns model Total Return (TRI) cash dividends; reported benchmark-relative spreads overstate "
    "true TRI alpha unless a TRI benchmark series is provided."
)


def _finite_float_or_none(val: float | None) -> float | None:
    if val is None or isinstance(val, bool) or not math.isfinite(val):
        return None
    return float(val)


def compute_bartlett_bandwidth(t_obs: int, horizon_sessions: int) -> int:
    """Approved Stage 1.4 WS1 bandwidth `q` capped at `floor(T / 3)`."""
    if t_obs < 3:
        return 0
    h = max(1, int(horizon_sessions))
    nw_term = (h - 1) + int(math.floor(4.0 * ((t_obs / 100.0) ** (2.0 / 9.0))))
    target = max(2 * h, nw_term)
    return min(t_obs // 3, target)


@dataclass(frozen=True)
class BartlettHACResult:
    """Gap-aware `1/T` PSD Bartlett HAC mean inference result."""

    mean: float | None
    se_iid: float | None
    se_hac: float | None
    omega_hac: float | None
    gamma0: float | None
    t_stat_iid: float | None
    t_stat_hac: float | None
    p_value_hac: float | None
    vif: float | None
    t_obs: int
    t_grid: int
    missing_fraction: float
    t_eff: float | None
    df: float | None
    bandwidth_q: int
    t_indep: int
    status: Literal["OK", "UNDERPOWERED", "ZERO_VARIANCE"]
    warnings: tuple[str, ...] = ()


def compute_bartlett_hac_mean_test(
    values: Sequence[float | None],
    *,
    horizon_sessions: int = 1,
    bandwidth_override: int | None = None,
    max_missing_fraction: float = 0.10,
    min_t_indep: int = 12,
    min_t_over_q: float = 5.0,
) -> BartlettHACResult:
    """Compute guaranteed-PSD `1/T` Bartlett HAC test on an ordered evaluation grid.

    Missing entries (`None` or non-finite) stay anchored at their grid timestamps rather than
    being linearly interpolated or collapsed adjacent, preserving lag geometry and PSD guarantees.
    """
    if horizon_sessions < 1:
        raise ValueError(f"horizon_sessions must be >= 1, got {horizon_sessions}")
    t_grid = len(values)
    warnings: list[str] = []
    if t_grid == 0:
        return BartlettHACResult(
            mean=None,
            se_iid=None,
            se_hac=None,
            omega_hac=None,
            gamma0=None,
            t_stat_iid=None,
            t_stat_hac=None,
            p_value_hac=None,
            vif=None,
            t_obs=0,
            t_grid=0,
            missing_fraction=1.0,
            t_eff=None,
            df=None,
            bandwidth_q=0,
            t_indep=0,
            status="UNDERPOWERED",
            warnings=("EMPTY_SERIES",),
        )

    clean_vals: list[float] = []
    mask_list: list[bool] = []
    for v in values:
        if v is not None and not isinstance(v, bool):
            fv = float(v)
            if math.isfinite(fv):
                clean_vals.append(fv)
                mask_list.append(True)
                continue
        mask_list.append(False)
    mask = np.asarray(mask_list, dtype=bool)
    obs_vals = np.asarray(clean_vals, dtype=np.float64)
    t_obs = int(obs_vals.size)
    missing_fraction = float(t_grid - t_obs) / float(t_grid)
    t_indep = 1 + ((t_grid - 1) // horizon_sessions) if t_grid >= 1 else 0

    if t_obs == 0:
        return BartlettHACResult(
            mean=None,
            se_iid=None,
            se_hac=None,
            omega_hac=None,
            gamma0=None,
            t_stat_iid=None,
            t_stat_hac=None,
            p_value_hac=None,
            vif=None,
            t_obs=0,
            t_grid=t_grid,
            missing_fraction=1.0,
            t_eff=None,
            df=None,
            bandwidth_q=0,
            t_indep=t_indep,
            status="UNDERPOWERED",
            warnings=("ALL_VALUES_MISSING",),
        )

    mean_val = float(np.mean(obs_vals))
    q_calc = (
        compute_bartlett_bandwidth(t_obs, horizon_sessions)
        if bandwidth_override is None
        else min(max(0, int(bandwidth_override)), max(0, t_obs - 1))
    )

    centered_grid = np.zeros(t_grid, dtype=np.float64)
    centered_grid[mask] = obs_vals - mean_val

    gamma0 = float(np.dot(centered_grid, centered_grid) / float(t_obs))
    if not math.isfinite(gamma0) or gamma0 <= 1e-16:
        warnings.append("ZERO_VARIANCE")
        return BartlettHACResult(
            mean=mean_val,
            se_iid=0.0,
            se_hac=0.0,
            omega_hac=0.0,
            gamma0=0.0,
            t_stat_iid=None,
            t_stat_hac=None,
            p_value_hac=None,
            vif=None,
            t_obs=t_obs,
            t_grid=t_grid,
            missing_fraction=missing_fraction,
            t_eff=None,
            df=None,
            bandwidth_q=q_calc,
            t_indep=t_indep,
            status="ZERO_VARIANCE",
            warnings=tuple(warnings),
        )

    # Power checks enforced cleanly BEFORE reporting hypothesis inference.
    if missing_fraction > max_missing_fraction:
        warnings.append(
            f"MISSING_IC_EXCEEDS_LIMIT:{missing_fraction:.3f}>{max_missing_fraction:.2f}"
        )
    if t_indep < min_t_indep:
        warnings.append(f"LOW_INDEPENDENT_PERIODS:{t_indep}<{min_t_indep}")
    if q_calc > 0 and (float(t_obs) / float(q_calc)) < min_t_over_q:
        warnings.append(f"LOW_T_OVER_Q:{t_obs / max(1, q_calc):.2f}<{min_t_over_q:.1f}")

    # PSD 1/T Bartlett estimator on ordered calendar grid (Fejér kernel nonnegative).
    omega_hac = gamma0
    for lag in range(1, q_calc + 1):
        if lag >= t_grid:
            break
        weight = 1.0 - (float(lag) / float(q_calc + 1))
        gamma_j = float(np.dot(centered_grid[lag:], centered_grid[:-lag]) / float(t_obs))
        omega_hac += 2.0 * weight * gamma_j

    if omega_hac < 0.0 and omega_hac > -1e-14:
        omega_hac = 0.0
    if omega_hac <= 0.0:
        omega_hac = max(1e-18, gamma0 * 1e-12)
        warnings.append("OMEGA_HAC_FLOORED_POSITIVE")

    se_iid = math.sqrt(gamma0 / float(t_obs))
    se_hac = math.sqrt(omega_hac / float(t_obs))
    vif = max(1.0, omega_hac / gamma0)
    t_eff = min(float(t_obs), max(2.0, float(t_obs) / vif))
    df = max(2.0, t_eff - 1.0)
    t_stat_iid = mean_val / se_iid if se_iid > 0.0 else None
    t_stat_hac = mean_val / se_hac if se_hac > 0.0 else None

    if warnings and any(
        w.startswith(("MISSING_IC_EXCEEDS_LIMIT", "LOW_INDEPENDENT_PERIODS", "LOW_T_OVER_Q"))
        for w in warnings
    ):
        return BartlettHACResult(
            mean=mean_val,
            se_iid=se_iid,
            se_hac=se_hac,
            omega_hac=omega_hac,
            gamma0=gamma0,
            t_stat_iid=t_stat_iid,
            t_stat_hac=t_stat_hac,
            p_value_hac=None,
            vif=vif,
            t_obs=t_obs,
            t_grid=t_grid,
            missing_fraction=missing_fraction,
            t_eff=t_eff,
            df=df,
            bandwidth_q=q_calc,
            t_indep=t_indep,
            status="UNDERPOWERED",
            warnings=tuple(warnings),
        )

    assert t_stat_hac is not None
    p_hac = float(2.0 * student_t.sf(abs(t_stat_hac), df=df))
    return BartlettHACResult(
        mean=mean_val,
        se_iid=se_iid,
        se_hac=se_hac,
        omega_hac=omega_hac,
        gamma0=gamma0,
        t_stat_iid=t_stat_iid,
        t_stat_hac=t_stat_hac,
        p_value_hac=_finite_float_or_none(p_hac),
        vif=vif,
        t_obs=t_obs,
        t_grid=t_grid,
        missing_fraction=missing_fraction,
        t_eff=t_eff,
        df=df,
        bandwidth_q=q_calc,
        t_indep=t_indep,
        status="OK",
        warnings=tuple(warnings),
    )


@dataclass(frozen=True)
class NonOverlappingICResult:
    """Primary non-overlapping `h`-step IC evaluation with phase stability & lag-1 residual check."""

    horizon_sessions: int
    n_nonov_obs: int
    mean_ic: float | None
    std_ic: float | None
    t_stat_nonov: float | None
    p_value_nonov: float | None
    icir_periodic: float | None
    icir_annualized: float | None
    residual_lag1_autocorr: float | None
    residual_lag1_p_value: float | None
    phase_means: tuple[float | None, ...]
    phase_sign_consistency: float | None
    status: Literal["OK", "UNDERPOWERED", "ZERO_VARIANCE"]
    warnings: tuple[str, ...] = ()


def compute_non_overlapping_ic_analysis(
    values: Sequence[float | None],
    *,
    horizon_sessions: int,
    primary_phase: int = 0,
    min_nonov_obs: int = 12,
    sessions_per_year: float = 252.0,
) -> NonOverlappingICResult:
    """Evaluate non-overlapping `h`-step Rank ICs and check all `h` phase alignments."""
    if horizon_sessions < 1:
        raise ValueError(f"horizon_sessions must be >= 1, got {horizon_sessions}")
    t_grid = len(values)
    phase0 = int(primary_phase) % horizon_sessions
    warnings: list[str] = []

    def _valid_at_phase(phase: int) -> np.ndarray:
        picked: list[float] = []
        for idx in range(phase, t_grid, horizon_sessions):
            raw_v = values[idx]
            if raw_v is not None and not isinstance(raw_v, bool):
                fv = float(raw_v)
                if math.isfinite(fv):
                    picked.append(fv)
        return np.asarray(picked, dtype=np.float64)

    primary_arr = _valid_at_phase(phase0)
    n_obs = int(primary_arr.size)

    # Evaluate phase robustness across every offset p in 0..h-1
    phase_means_list: list[float | None] = []
    for p in range(horizon_sessions):
        p_arr = _valid_at_phase(p)
        phase_means_list.append(float(np.mean(p_arr)) if p_arr.size >= 4 else None)

    finite_phase_means = [m for m in phase_means_list if m is not None and m != 0.0]
    if n_obs == 0:
        return NonOverlappingICResult(
            horizon_sessions=horizon_sessions,
            n_nonov_obs=0,
            mean_ic=None,
            std_ic=None,
            t_stat_nonov=None,
            p_value_nonov=None,
            icir_periodic=None,
            icir_annualized=None,
            residual_lag1_autocorr=None,
            residual_lag1_p_value=None,
            phase_means=tuple(phase_means_list),
            phase_sign_consistency=None,
            status="UNDERPOWERED",
            warnings=("NO_VALID_NONOV_OBSERVATIONS",),
        )

    mean_ic = float(np.mean(primary_arr))
    if n_obs < 2:
        warnings.append(f"LOW_NONOV_COUNT:{n_obs}<{min_nonov_obs}")
        return NonOverlappingICResult(
            horizon_sessions=horizon_sessions,
            n_nonov_obs=n_obs,
            mean_ic=mean_ic,
            std_ic=None,
            t_stat_nonov=None,
            p_value_nonov=None,
            icir_periodic=None,
            icir_annualized=None,
            residual_lag1_autocorr=None,
            residual_lag1_p_value=None,
            phase_means=tuple(phase_means_list),
            phase_sign_consistency=None,
            status="UNDERPOWERED",
            warnings=tuple(warnings),
        )

    std_ic = float(np.std(primary_arr, ddof=1))
    if not math.isfinite(std_ic) or std_ic <= 1e-16:
        warnings.append("ZERO_VARIANCE")
        return NonOverlappingICResult(
            horizon_sessions=horizon_sessions,
            n_nonov_obs=n_obs,
            mean_ic=mean_ic,
            std_ic=0.0,
            t_stat_nonov=None,
            p_value_nonov=None,
            icir_periodic=None,
            icir_annualized=None,
            residual_lag1_autocorr=None,
            residual_lag1_p_value=None,
            phase_means=tuple(phase_means_list),
            phase_sign_consistency=None,
            status="ZERO_VARIANCE",
            warnings=tuple(warnings),
        )

    icir_per = mean_ic / std_ic
    icir_ann = icir_per * math.sqrt(sessions_per_year / float(horizon_sessions))
    se_ic = std_ic / math.sqrt(float(n_obs))
    t_stat = mean_ic / se_ic

    lag1_r: float | None = None
    lag1_p: float | None = None
    if n_obs >= 5:
        x0 = primary_arr[:-1] - mean_ic
        x1 = primary_arr[1:] - mean_ic
        denom = math.sqrt(float(np.dot(x0, x0) * np.dot(x1, x1)))
        if denom > 1e-16:
            r_val = float(np.dot(x0, x1) / denom)
            r_val = max(-0.999999, min(0.999999, r_val))
            lag1_r = r_val
            m_pairs = n_obs - 1
            t_r = r_val * math.sqrt(float(m_pairs - 2) / max(1e-12, 1.0 - r_val * r_val))
            lag1_p = float(2.0 * student_t.sf(abs(t_r), df=max(1, m_pairs - 2)))
            if abs(lag1_r) > 0.25 and lag1_p < 0.05:
                warnings.append("NONOV_RESIDUAL_AUTOCORR")

    sign_cons: float | None = None
    if mean_ic != 0.0 and finite_phase_means:
        primary_sign = 1 if mean_ic > 0 else -1
        same = sum(1 for m in finite_phase_means if (1 if m > 0 else -1) == primary_sign)
        sign_cons = same / float(len(finite_phase_means))
        if sign_cons < 0.70:
            warnings.append("PHASE_INSTABILITY")

    if n_obs < min_nonov_obs:
        warnings.append(f"LOW_NONOV_COUNT:{n_obs}<{min_nonov_obs}")
        return NonOverlappingICResult(
            horizon_sessions=horizon_sessions,
            n_nonov_obs=n_obs,
            mean_ic=mean_ic,
            std_ic=std_ic,
            t_stat_nonov=t_stat,
            p_value_nonov=None,
            icir_periodic=icir_per,
            icir_annualized=icir_ann,
            residual_lag1_autocorr=lag1_r,
            residual_lag1_p_value=lag1_p,
            phase_means=tuple(phase_means_list),
            phase_sign_consistency=sign_cons,
            status="UNDERPOWERED",
            warnings=tuple(warnings),
        )

    p_nonov = float(2.0 * student_t.sf(abs(t_stat), df=n_obs - 1))
    return NonOverlappingICResult(
        horizon_sessions=horizon_sessions,
        n_nonov_obs=n_obs,
        mean_ic=mean_ic,
        std_ic=std_ic,
        t_stat_nonov=t_stat,
        p_value_nonov=_finite_float_or_none(p_nonov),
        icir_periodic=icir_per,
        icir_annualized=icir_ann,
        residual_lag1_autocorr=lag1_r,
        residual_lag1_p_value=lag1_p,
        phase_means=tuple(phase_means_list),
        phase_sign_consistency=sign_cons,
        status="OK",
        warnings=tuple(warnings),
    )


@dataclass(frozen=True)
class CrossSectionFactorEvaluation:
    """Complete conservative statistical inference report for `(factor_code, horizon_sessions)`."""

    factor_code: str
    horizon_sessions: int
    scenario: Literal["baseline_observed", "stress_minus_100"]
    evaluation_dates: tuple[date, ...]
    daily_ic_series: tuple[float | None, ...]
    daily_n_pairs: tuple[int, ...]
    mean_daily_ic: float | None
    std_daily_ic: float | None
    hac_result: BartlettHACResult
    hac_2h_floor_result: BartlettHACResult
    non_overlapping: NonOverlappingICResult
    p_cons: float | None
    mean_q5_minus_q1_step_return: float | None
    mean_quintile_step_returns: dict[int, float | None]
    quintile_monotonicity_rho: float | None
    delisting_disclosure: DelistingExposureSummary | None
    status: Literal["OK", "UNDERPOWERED", "ZERO_VARIANCE"]
    warnings: tuple[str, ...] = ()
    note_overlapping_icir_prohibited: str = (
        "Annualized ICIR is derived strictly from non-overlapping h-step ICs via sqrt(252/h); "
        "overlapping daily IC/std * sqrt(252) is never used."
    )


def _extract_valid_date_return(
    panel: PITPanel,
    *,
    factor_code: str,
    horizon_sessions: int,
    trading_date: date,
    scenario: Literal["baseline_observed", "stress_minus_100"],
    return_column: Literal["return_tot", "return_resid"] = "return_tot",
) -> dict[int, float]:
    """Return finite forward return map for `trading_date`, keeping stress scenario segregated."""
    fwd_map = panel.forward_returns.get(horizon_sessions, {}).get(trading_date, {})
    stress_map = panel.stress_minus_100_returns.get(horizon_sessions, {}).get(trading_date, {})
    out: dict[int, float] = {}
    for iid, obs in fwd_map.items():
        val = obs.return_resid if return_column == "return_resid" else obs.return_tot
        if val is not None and math.isfinite(val):
            out[iid] = float(val)
        elif scenario == "stress_minus_100" and iid in stress_map:
            out[iid] = float(stress_map[iid])
    return out


def evaluate_panel_factor_statistics(
    panel: PITPanel,
    *,
    factor_code: str,
    horizon_sessions: int,
    scenario: Literal["baseline_observed", "stress_minus_100"] = "baseline_observed",
    return_column: Literal["return_tot", "return_resid"] = "return_tot",
    max_missing_fraction: float = 0.10,
) -> CrossSectionFactorEvaluation:
    """Compute Rank IC time-series, PSD Bartlett HAC, non-overlapping IC, and `p_cons` from PITPanel."""
    if factor_code not in panel.processed_factors:
        raise KeyError(f"factor_code={factor_code!r} not built in PITPanel")
    if horizon_sessions not in panel.forward_returns:
        raise KeyError(f"horizon_sessions={horizon_sessions} not built in PITPanel")

    eval_dates = tuple(panel.evaluation_dates)
    ic_series: list[float | None] = []
    n_pairs_list: list[int] = []
    q_buckets_returns: dict[int, list[float]] = {q: [] for q in range(1, 6)}
    spreads: list[float] = []

    for d_t in eval_dates:
        proc = panel.processed_factors[factor_code][d_t]
        active_ranks = proc.neutralized_ranks if proc.neutralized_ranks else proc.uniform_ranks
        if proc.zero_variance or proc.low_breadth_ic or not active_ranks:
            ic_series.append(None)
            n_pairs_list.append(0)
            continue

        ret_map = _extract_valid_date_return(
            panel,
            factor_code=factor_code,
            horizon_sessions=horizon_sessions,
            trading_date=d_t,
            scenario=scenario,
            return_column=return_column,
        )
        paired_iids = sorted(iid for iid in active_ranks if iid in ret_map)
        n_pairs = len(paired_iids)
        n_pairs_list.append(n_pairs)
        if n_pairs < panel.config.ic_min_n:
            ic_series.append(None)
            continue

        x_vals = np.asarray([active_ranks[iid] for iid in paired_iids], dtype=np.float64)
        y_vals = np.asarray([ret_map[iid] for iid in paired_iids], dtype=np.float64)
        if float(np.std(x_vals)) <= 1e-15 or float(np.std(y_vals)) <= 1e-15:
            ic_series.append(None)
            continue

        rho_res = spearmanr(x_vals, y_vals)
        rho_val = float(rho_res.statistic)
        ic_series.append(rho_val if math.isfinite(rho_val) else None)

        if not proc.low_breadth_quintile and proc.quintile_buckets:
            q_means_d: dict[int, float] = {}
            for q in range(1, 6):
                q_rets = [ret_map[iid] for iid, bkt in proc.quintile_buckets.items() if bkt == q and iid in ret_map]
                if q_rets:
                    m_q = float(np.mean(q_rets))
                    q_buckets_returns[q].append(m_q)
                    q_means_d[q] = m_q
            if 1 in q_means_d and 5 in q_means_d:
                spreads.append(q_means_d[5] - q_means_d[1])

    valid_ics = [v for v in ic_series if v is not None]
    mean_daily = float(np.mean(valid_ics)) if valid_ics else None
    std_daily = float(np.std(valid_ics, ddof=1)) if len(valid_ics) >= 2 else None

    hac_res = compute_bartlett_hac_mean_test(
        ic_series,
        horizon_sessions=horizon_sessions,
        max_missing_fraction=max_missing_fraction,
    )
    q_2h_eff = min(max(0, hac_res.t_obs // 3), max(hac_res.bandwidth_q, 2 * horizon_sessions))
    hac_2h_res = (
        hac_res
        if q_2h_eff == hac_res.bandwidth_q
        else compute_bartlett_hac_mean_test(
            ic_series,
            horizon_sessions=horizon_sessions,
            bandwidth_override=q_2h_eff,
            max_missing_fraction=max_missing_fraction,
        )
    )
    nonov_res = compute_non_overlapping_ic_analysis(
        ic_series,
        horizon_sessions=horizon_sessions,
    )

    warnings: list[str] = list(hac_res.warnings)
    for w in nonov_res.warnings:
        if w not in warnings:
            warnings.append(w)
    if scenario == "stress_minus_100":
        warnings.append("STRESS_MINUS_100_SCENARIO")

    if hac_res.status == "ZERO_VARIANCE" or nonov_res.status == "ZERO_VARIANCE":
        status: Literal["OK", "UNDERPOWERED", "ZERO_VARIANCE"] = "ZERO_VARIANCE"
        p_cons: float | None = None
    elif (
        hac_res.status != "OK"
        or hac_2h_res.status != "OK"
        or nonov_res.status != "OK"
        or hac_2h_res.p_value_hac is None
        or nonov_res.p_value_nonov is None
    ):
        status = "UNDERPOWERED"
        p_cons = None
    else:
        status = "OK"
        p_cons = max(nonov_res.p_value_nonov, hac_2h_res.p_value_hac)

    mean_q_map = {
        q: (float(np.mean(q_buckets_returns[q])) if q_buckets_returns[q] else None)
        for q in range(1, 6)
    }
    mono_pairs = [(q, val) for q, val in mean_q_map.items() if val is not None]
    mono_rho: float | None = None
    if len(mono_pairs) == 5:
        r_m = float(spearmanr([p[0] for p in mono_pairs], [p[1] for p in mono_pairs]).statistic)
        mono_rho = r_m if math.isfinite(r_m) else None

    return CrossSectionFactorEvaluation(
        factor_code=factor_code,
        horizon_sessions=horizon_sessions,
        scenario=scenario,
        evaluation_dates=eval_dates,
        daily_ic_series=tuple(ic_series),
        daily_n_pairs=tuple(n_pairs_list),
        mean_daily_ic=mean_daily,
        std_daily_ic=std_daily,
        hac_result=hac_res,
        hac_2h_floor_result=hac_2h_res,
        non_overlapping=nonov_res,
        p_cons=p_cons,
        mean_q5_minus_q1_step_return=float(np.mean(spreads)) if spreads else None,
        mean_quintile_step_returns=mean_q_map,
        quintile_monotonicity_rho=mono_rho,
        delisting_disclosure=panel.delisting_summary_by_horizon.get(horizon_sessions),
        status=status,
        warnings=tuple(warnings),
    )


@dataclass(frozen=True)
class DecayCurvePoint:
    horizon_sessions: int
    mean_daily_ic: float | None
    mean_nonov_ic: float | None
    icir_annualized: float | None
    p_cons: float | None
    status: Literal["OK", "UNDERPOWERED", "ZERO_VARIANCE"]


def compute_ic_decay_curve(
    panel: PITPanel,
    *,
    factor_code: str,
    scenario: Literal["baseline_observed", "stress_minus_100"] = "baseline_observed",
    return_column: Literal["return_tot", "return_resid"] = "return_tot",
) -> tuple[DecayCurvePoint, ...]:
    """Compute Rank IC decay curve across all horizons present in `PITPanel`."""
    points: list[DecayCurvePoint] = []
    for h in sorted(panel.forward_returns.keys()):
        res = evaluate_panel_factor_statistics(
            panel,
            factor_code=factor_code,
            horizon_sessions=h,
            scenario=scenario,
            return_column=return_column,
        )
        points.append(
            DecayCurvePoint(
                horizon_sessions=h,
                mean_daily_ic=res.mean_daily_ic,
                mean_nonov_ic=res.non_overlapping.mean_ic,
                icir_annualized=res.non_overlapping.icir_annualized,
                p_cons=res.p_cons,
                status=res.status,
            )
        )
    return tuple(points)


# ═══════════════════════════════════════════════════════════════════════════════
# Jegadeesh-Titman K-Tranche Overlapping Quintile Simulator
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class JTTrancheResult:
    """Jegadeesh-Titman overlapping `K`-tranche quintile portfolio statistics."""

    factor_code: str
    horizon_sessions: int
    rebalance_sessions: int
    n_tranches_k: int
    scenario: Literal["baseline_observed", "stress_minus_100"]
    step_dates: tuple[date, ...]
    quintile_gross_step_returns: dict[int, tuple[float, ...]]
    quintile_net_step_returns: dict[int, tuple[float, ...]]
    long_short_gross_step_returns: tuple[float, ...]
    long_short_net_step_returns: tuple[float, ...]
    q5_excess_over_ew_gross_step_returns: tuple[float, ...]
    q5_excess_over_ew_net_step_returns: tuple[float, ...]
    mean_one_way_turnover_q5: float | None
    mean_one_way_turnover_q1: float | None
    theoretical_non_overlapping_turnover: float
    effective_one_way_cost_bps: float
    breakeven_one_way_cost_bps_ls: float | None
    breakeven_one_way_cost_bps_q5_excess: float | None
    cost_schedule_version: str
    is_verified_exchange_tariff: bool
    delisting_disclosure: DelistingExposureSummary | None
    notices: tuple[str, ...]
    status: Literal["OK", "UNDERPOWERED"]


def estimate_one_way_delivery_cost_bps(
    *,
    cost_config: CostConfig | None = None,
    slippage_config: SlippageConfig | None = None,
    sample_notional_inr: Decimal = Decimal("100000"),
) -> tuple[float, str, bool]:
    """Compute effective average one-way friction in bps from Stage 1.3 CostSchedule & SlippageModel."""
    cfg_cost = cost_config or CostConfig()
    cfg_slip = slippage_config or SlippageConfig()
    sched = CostSchedule.from_config(cfg_cost)
    px = Decimal("100.00")
    qty = max(1, int(sample_notional_inr // px))
    c_buy = sched.compute_charges("BUY", px, qty)
    c_sell = sched.compute_charges("SELL", px, qty)
    avg_stat_pct = float(
        (c_buy.total / c_buy.gross_amount + c_sell.total / c_sell.gross_amount) / Decimal("2")
    )
    stat_bps = avg_stat_pct * 10_000.0
    slip_bps = float(cfg_slip.base_bps)
    return stat_bps + slip_bps, sched.version, sched.is_verified_exchange_tariff


def simulate_jt_tranche_quintiles(
    panel: PITPanel,
    dataset: HistoricalDataset,
    *,
    factor_code: str,
    horizon_sessions: int,
    rebalance_sessions: int = 5,
    scenario: Literal["baseline_observed", "stress_minus_100"] = "baseline_observed",
    cost_config: CostConfig | None = None,
    slippage_config: SlippageConfig | None = None,
) -> JTTrancheResult:
    """Simulate staggered `K = ceil(h / step)` overlapping tranches with `1/K` turnover dampening."""
    if factor_code not in panel.processed_factors:
        raise KeyError(f"factor_code={factor_code!r} not present in PITPanel")
    if rebalance_sessions < 1 or rebalance_sessions > horizon_sessions:
        raise ValueError(
            f"Require 1 <= rebalance_sessions <= horizon_sessions ({horizon_sessions}), got {rebalance_sessions}"
        )

    k_tranches = math.ceil(float(horizon_sessions) / float(rebalance_sessions))
    cost_bps_one_way, sched_ver, verified_tariff = estimate_one_way_delivery_cost_bps(
        cost_config=cost_config,
        slippage_config=slippage_config,
    )
    cost_rate_one_way = cost_bps_one_way / 10_000.0

    eval_dates = list(panel.evaluation_dates)
    all_sessions = list(panel.sessions)
    session_idx = {d: i for i, d in enumerate(all_sessions)}

    # Select causal rebalance schedule along evaluation dates spaced by rebalance_sessions
    rebal_indices: list[int] = list(range(0, len(eval_dates), rebalance_sessions))
    notices: list[str] = [COST_ASSUMPTION_NOTICE, PRI_VS_TRI_NOTE]
    if scenario == "stress_minus_100":
        notices.append("STRESS_MINUS_100_SCENARIO: unresolved delistings priced at -100% (-1.0) in step exits.")

    if len(rebal_indices) < 2:
        return JTTrancheResult(
            factor_code=factor_code,
            horizon_sessions=horizon_sessions,
            rebalance_sessions=rebalance_sessions,
            n_tranches_k=k_tranches,
            scenario=scenario,
            step_dates=(),
            quintile_gross_step_returns={q: () for q in range(1, 6)},
            quintile_net_step_returns={q: () for q in range(1, 6)},
            long_short_gross_step_returns=(),
            long_short_net_step_returns=(),
            q5_excess_over_ew_gross_step_returns=(),
            q5_excess_over_ew_net_step_returns=(),
            mean_one_way_turnover_q5=None,
            mean_one_way_turnover_q1=None,
            theoretical_non_overlapping_turnover=1.0 / float(k_tranches),
            effective_one_way_cost_bps=cost_bps_one_way,
            breakeven_one_way_cost_bps_ls=None,
            breakeven_one_way_cost_bps_q5_excess=None,
            cost_schedule_version=sched_ver,
            is_verified_exchange_tariff=verified_tariff,
            delisting_disclosure=panel.delisting_summary_by_horizon.get(horizon_sessions),
            notices=tuple(notices),
            status="UNDERPOWERED",
        )

    # Tranche slots c in 0..k_tranches-1 hold {q: {iid: weight}}
    tranches: list[dict[int, dict[int, float]]] = [{q: {} for q in range(1, 6)} for _ in range(k_tranches)]
    tranche_ew: list[dict[int, float]] = [{} for _ in range(k_tranches)]

    step_dates: list[date] = []
    q_gross: dict[int, list[float]] = {q: [] for q in range(1, 6)}
    q_net: dict[int, list[float]] = {q: [] for q in range(1, 6)}
    ls_gross: list[float] = []
    ls_net: list[float] = []
    q5_ex_gross: list[float] = []
    q5_ex_net: list[float] = []
    q5_turnovers: list[float] = []
    q1_turnovers: list[float] = []

    def _agg_weights(slots: Sequence[dict[int, float]], active_n: int) -> dict[int, float]:
        merged: dict[int, float] = {}
        scale = 1.0 / float(max(1, active_n))
        for s in slots:
            for iid_w, w in s.items():
                merged[iid_w] = merged.get(iid_w, 0.0) + w * scale
        return merged

    def _one_way_turnover(w_prev: dict[int, float], w_next: dict[int, float]) -> float:
        all_keys = set(w_prev) | set(w_next)
        return 0.5 * sum(abs(w_next.get(k, 0.0) - w_prev.get(k, 0.0)) for k in all_keys)

    def _step_return_for_weights(
        weights: dict[int, float],
        *,
        t_start: date,
        t_end: date,
        delta_sessions: int,
        ret_cache: dict[int, float | None],
    ) -> float | None:
        if not weights:
            return None
        w_sum = 0.0
        r_sum = 0.0
        idx_start = session_idx[t_start]
        for iid_w, w in weights.items():
            if iid_w not in ret_cache:
                obs: ForwardReturnObservation = compute_forward_return_for_instrument(
                    dataset,
                    iid_w,
                    sessions=all_sessions,
                    idx_t=idx_start,
                    horizon_sessions=delta_sessions,
                    exit_convention=panel.config.exit_convention,
                    include_synthetic=panel.config.universe.include_synthetic,
                    max_exit_wait_sessions=panel.config.max_exit_wait_sessions,
                )
                if obs.return_tot is not None and math.isfinite(obs.return_tot):
                    ret_cache[iid_w] = float(obs.return_tot)
                elif scenario == "stress_minus_100" and (
                    obs.status in ("UNRESOLVED_DELISTING", "UNRESOLVED_SUSPENSION")
                    or (
                        obs.status == "INELIGIBLE_ENTRY"
                        and (meta_i := dataset.instruments.get(iid_w)) is not None
                        and meta_i.delisted_date is not None
                        and t_start <= meta_i.delisted_date <= t_end
                    )
                ):
                    ret_cache[iid_w] = -1.0
                else:
                    ret_cache[iid_w] = None
            r_i = ret_cache[iid_w]
            if r_i is not None:
                r_sum += w * r_i
                w_sum += w
        return (r_sum / w_sum) if w_sum > 1e-12 else None

    prev_agg_q: dict[int, dict[int, float]] = {q: {} for q in range(1, 6)}
    filled_cohort_steps = 0
    slot_populated = [False] * k_tranches

    for m_pos in range(len(rebal_indices) - 1):
        d_m = eval_dates[rebal_indices[m_pos]]
        d_next = eval_dates[rebal_indices[m_pos + 1]]
        delta_sess = session_idx[d_next] - session_idx[d_m]
        if delta_sess <= 0:
            continue

        proc = panel.processed_factors[factor_code][d_m]
        if proc.zero_variance or proc.low_breadth_quintile or not proc.quintile_buckets:
            continue

        slot = filled_cohort_steps % k_tranches
        slot_populated[slot] = True
        filled_cohort_steps += 1
        active_n = sum(1 for flag in slot_populated if flag)

        new_slot_q: dict[int, dict[int, float]] = {q: {} for q in range(1, 6)}
        eligible_buckets = proc.quintile_buckets
        for q in range(1, 6):
            members = sorted(iid for iid, bkt in eligible_buckets.items() if bkt == q)
            if members:
                w_q = 1.0 / float(len(members))
                new_slot_q[q] = {iid: w_q for iid in members}
        tranches[slot] = new_slot_q

        all_m = sorted(eligible_buckets.keys())
        w_ew = 1.0 / float(len(all_m))
        tranche_ew[slot] = {iid: w_ew for iid in all_m}

        curr_agg_q = {
            q: _agg_weights([tranches[s][q] for s in range(k_tranches) if slot_populated[s]], active_n)
            for q in range(1, 6)
        }
        curr_agg_ew = _agg_weights(
            [tranche_ew[s] for s in range(k_tranches) if slot_populated[s]],
            active_n,
        )

        to_q = {q: _one_way_turnover(prev_agg_q[q], curr_agg_q[q]) for q in range(1, 6)}

        ret_cache: dict[int, float | None] = {}
        r_g_q = {
            q: _step_return_for_weights(
                curr_agg_q[q], t_start=d_m, t_end=d_next, delta_sessions=delta_sess, ret_cache=ret_cache
            )
            for q in range(1, 6)
        }
        r_g_ew = _step_return_for_weights(
            curr_agg_ew, t_start=d_m, t_end=d_next, delta_sessions=delta_sess, ret_cache=ret_cache
        )

        if any(r_g_q[q] is None for q in range(1, 6)) or r_g_ew is None:
            prev_agg_q = curr_agg_q
            continue

        step_dates.append(d_m)
        q5_turnovers.append(to_q[5])
        q1_turnovers.append(to_q[1])
        # Round-trip/step friction proportional to 2 * one-way turnover (sell+buy legs equal one-way*2)
        for q in range(1, 6):
            rg = float(r_g_q[q])  # type: ignore[arg-type]
            cost_q = 2.0 * to_q[q] * cost_rate_one_way
            q_gross[q].append(rg)
            q_net[q].append(rg - cost_q)

        ls_g = float(r_g_q[5]) - float(r_g_q[1])  # type: ignore[arg-type]
        ls_cost = 2.0 * (to_q[5] + to_q[1]) * cost_rate_one_way
        ls_gross.append(ls_g)
        ls_net.append(ls_g - ls_cost)

        ex_g = float(r_g_q[5]) - float(r_g_ew)  # type: ignore[arg-type]
        ex_cost = 2.0 * to_q[5] * cost_rate_one_way
        q5_ex_gross.append(ex_g)
        q5_ex_net.append(ex_g - ex_cost)

        # After step return accrual, mark previous weights equal to current (approximate driftless rebalance grid)
        prev_agg_q = curr_agg_q

    status: Literal["OK", "UNDERPOWERED"] = "OK" if len(step_dates) >= 6 else "UNDERPOWERED"
    be_ls: float | None = None
    if ls_gross and (q5_turnovers or q1_turnovers):
        avg_turn_ls = float(np.mean(q5_turnovers) + np.mean(q1_turnovers))
        if avg_turn_ls > 1e-12:
            be_ls = (float(np.mean(ls_gross)) / (2.0 * avg_turn_ls)) * 10_000.0
    be_q5_ex: float | None = None
    if q5_ex_gross and q5_turnovers:
        avg_turn_q5 = float(np.mean(q5_turnovers))
        if avg_turn_q5 > 1e-12:
            be_q5_ex = (float(np.mean(q5_ex_gross)) / (2.0 * avg_turn_q5)) * 10_000.0

    return JTTrancheResult(
        factor_code=factor_code,
        horizon_sessions=horizon_sessions,
        rebalance_sessions=rebalance_sessions,
        n_tranches_k=k_tranches,
        scenario=scenario,
        step_dates=tuple(step_dates),
        quintile_gross_step_returns={q: tuple(v) for q, v in q_gross.items()},
        quintile_net_step_returns={q: tuple(v) for q, v in q_net.items()},
        long_short_gross_step_returns=tuple(ls_gross),
        long_short_net_step_returns=tuple(ls_net),
        q5_excess_over_ew_gross_step_returns=tuple(q5_ex_gross),
        q5_excess_over_ew_net_step_returns=tuple(q5_ex_net),
        mean_one_way_turnover_q5=float(np.mean(q5_turnovers)) if q5_turnovers else None,
        mean_one_way_turnover_q1=float(np.mean(q1_turnovers)) if q1_turnovers else None,
        theoretical_non_overlapping_turnover=1.0 / float(k_tranches),
        effective_one_way_cost_bps=cost_bps_one_way,
        breakeven_one_way_cost_bps_ls=_finite_float_or_none(be_ls),
        breakeven_one_way_cost_bps_q5_excess=_finite_float_or_none(be_q5_ex),
        cost_schedule_version=sched_ver,
        is_verified_exchange_tariff=verified_tariff,
        delisting_disclosure=panel.delisting_summary_by_horizon.get(horizon_sessions),
        notices=tuple(notices),
        status=status,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Multiple Testing (Holm & Benjamini-Yekutieli) & Periodic Deflated Sharpe Ratio
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class TrialCounterLedger:
    """Tracks every pre-registered and exploratory test attempt (never dropping failures)."""

    tier_a_registered_m: int = 5
    family_counts: dict[str, int] = field(default_factory=dict)
    total_global_trials: int = 0

    def record_trials(self, family: str, count: int, *, is_tier_a: bool = False) -> tuple[int, int]:
        if count < 0:
            raise ValueError(f"count must be >= 0, got {count}")
        self.total_global_trials += count
        if is_tier_a:
            self.family_counts["TIER_A"] = self.tier_a_registered_m
            return self.tier_a_registered_m, max(self.total_global_trials, self.tier_a_registered_m)
        prev = self.family_counts.get(family, 0)
        new_f = prev + count
        self.family_counts[family] = new_f
        return new_f, self.total_global_trials


@dataclass(frozen=True)
class MultipleTestingEntry:
    trial_id: str
    raw_p_value: float | None
    adjusted_p_value: float
    rejected: bool
    is_valid_trial: bool


@dataclass(frozen=True)
class MultipleTestingResult:
    method: Literal["holm_bonferroni", "benjamini_yekutieli"]
    alpha: float
    m_trials: int
    n_valid_p_values: int
    entries: tuple[MultipleTestingEntry, ...]


def apply_holm_bonferroni(
    p_values: dict[str, float | None],
    *,
    m_total: int | None = None,
    alpha: float = 0.05,
) -> MultipleTestingResult:
    """Step-down Holm-Bonferroni correction counting ALL `m_total` registered hypotheses (`M_TierA = 5`)."""
    if not p_values:
        return MultipleTestingResult("holm_bonferroni", alpha, m_total or 0, 0, ())
    m = max(len(p_values), m_total if m_total is not None else len(p_values))
    items: list[tuple[str, float, float | None, bool]] = []
    n_valid = 0
    for k, raw in p_values.items():
        if raw is None or isinstance(raw, bool) or not math.isfinite(float(raw)):
            items.append((k, 1.0, None, False))
        else:
            p_clip = max(0.0, min(1.0, float(raw)))
            n_valid += 1
            items.append((k, p_clip, p_clip, True))

    sorted_idx = sorted(range(len(items)), key=lambda idx: items[idx][1])
    adj_by_pos: list[float] = [1.0] * len(items)
    running_max = 0.0
    for rank_0, orig_idx in enumerate(sorted_idx):
        p_val = items[orig_idx][1]
        mult = float(m - rank_0)
        cand = min(1.0, p_val * mult)
        running_max = max(running_max, cand)
        adj_by_pos[orig_idx] = running_max

    entries = tuple(
        MultipleTestingEntry(
            trial_id=items[idx][0],
            raw_p_value=items[idx][2],
            adjusted_p_value=adj_by_pos[idx],
            rejected=bool(items[idx][3] and adj_by_pos[idx] <= alpha),
            is_valid_trial=items[idx][3],
        )
        for idx in range(len(items))
    )
    return MultipleTestingResult(
        method="holm_bonferroni",
        alpha=alpha,
        m_trials=m,
        n_valid_p_values=n_valid,
        entries=entries,
    )


def apply_benjamini_yekutieli(
    p_values: dict[str, float | None],
    *,
    m_total: int | None = None,
    alpha: float = 0.05,
) -> MultipleTestingResult:
    """Dependent Benjamini-Yekutieli FDR preserving `m_total` including failed/underpowered trials."""
    if not p_values:
        return MultipleTestingResult("benjamini_yekutieli", alpha, m_total or 0, 0, ())
    m = max(len(p_values), m_total if m_total is not None else len(p_values))
    keys = list(p_values.keys())
    valid_flags: list[bool] = []
    raw_list: list[float | None] = []
    p_vec = np.ones(m, dtype=np.float64)

    for i, k in enumerate(keys):
        raw = p_values[k]
        if raw is None or isinstance(raw, bool) or not math.isfinite(float(raw)):
            valid_flags.append(False)
            raw_list.append(None)
            p_vec[i] = 1.0
        else:
            clipped = max(0.0, min(1.0, float(raw)))
            valid_flags.append(True)
            raw_list.append(clipped)
            p_vec[i] = clipped

    # Unobserved/prior failed trials at indices len(keys)..m-1 remain at p = 1.0 inside p_vec.
    q_all = false_discovery_control(p_vec, method="by")
    entries = tuple(
        MultipleTestingEntry(
            trial_id=keys[i],
            raw_p_value=raw_list[i],
            adjusted_p_value=float(min(1.0, max(0.0, q_all[i]))),
            rejected=bool(valid_flags[i] and float(q_all[i]) <= alpha),
            is_valid_trial=valid_flags[i],
        )
        for i in range(len(keys))
    )
    return MultipleTestingResult(
        method="benjamini_yekutieli",
        alpha=alpha,
        m_trials=m,
        n_valid_p_values=sum(1 for f in valid_flags if f),
        entries=entries,
    )


def expected_max_standard_normal_order_stat(m_trials: int) -> float:
    """Exact Bailey-López de Prado (2014) Gaussian extreme-value approximation `Z_0(M)`."""
    if m_trials <= 1:
        return 0.0
    m = float(m_trials)
    p1 = min(1.0 - 1e-15, max(1e-15, 1.0 - 1.0 / m))
    p2 = min(1.0 - 1e-15, max(1e-15, 1.0 - 1.0 / (m * math.e)))
    return float((1.0 - EULER_MASCHERONI) * norm.ppf(p1) + EULER_MASCHERONI * norm.ppf(p2))


@dataclass(frozen=True)
class DeflatedSharpeResult:
    """Periodic (non-annualized) Bailey-López de Prado Deflated Sharpe Ratio evaluation."""

    n_obs: int
    m_trials: int
    periodic_sharpe: float | None
    periodic_benchmark_sr0: float | None
    z_0_m: float
    skewness: float | None
    raw_kurtosis: float | None
    excess_kurtosis: float | None
    dsr_probability: float | None
    z_score: float | None
    status: Literal["OK", "UNDERPOWERED", "ZERO_VARIANCE"]
    warnings: tuple[str, ...] = ()


def compute_deflated_sharpe_ratio(
    periodic_returns: Sequence[float],
    *,
    m_trials: int = 1,
    risk_free_rate_annual: float = 0.06,
    periods_per_year: float = 252.0,
    trial_sharpe_variance: float | None = None,
    effective_n_obs: int | None = None,
) -> DeflatedSharpeResult:
    """Compute exact non-annualized periodic Deflated Sharpe Ratio (Bailey & López de Prado 2014)."""
    if m_trials < 1:
        raise ValueError(f"m_trials must be >= 1, got {m_trials}")
    arr = np.asarray(
        [float(x) for x in periodic_returns if x is not None and not isinstance(x, bool) and math.isfinite(float(x))],
        dtype=np.float64,
    )
    n_raw = int(arr.size)
    n_eff = int(effective_n_obs) if effective_n_obs is not None else n_raw
    z0_m = expected_max_standard_normal_order_stat(m_trials)

    if n_raw < 12 or n_eff < 12:
        return DeflatedSharpeResult(
            n_obs=n_eff,
            m_trials=m_trials,
            periodic_sharpe=None,
            periodic_benchmark_sr0=None,
            z_0_m=z0_m,
            skewness=None,
            raw_kurtosis=None,
            excess_kurtosis=None,
            dsr_probability=None,
            z_score=None,
            status="UNDERPOWERED",
            warnings=("INSUFFICIENT_OBSERVATIONS_FOR_DSR",),
        )

    rf_per = ((1.0 + risk_free_rate_annual) ** (1.0 / periods_per_year)) - 1.0 if periods_per_year > 0 else 0.0
    ex = arr - rf_per
    std_per = float(np.std(ex, ddof=1))
    if not math.isfinite(std_per) or std_per <= 1e-15:
        return DeflatedSharpeResult(
            n_obs=n_eff,
            m_trials=m_trials,
            periodic_sharpe=None,
            periodic_benchmark_sr0=None,
            z_0_m=z0_m,
            skewness=None,
            raw_kurtosis=None,
            excess_kurtosis=None,
            dsr_probability=None,
            z_score=None,
            status="ZERO_VARIANCE",
            warnings=("ZERO_VARIANCE",),
        )

    sr_per = float(np.mean(ex)) / std_per
    g3 = float(skew(ex, bias=False))
    g4_raw = float(kurtosis(ex, fisher=False, bias=False))
    g4_exc = g4_raw - 3.0

    # When cross-sectional trial Sharpe variance is omitted, use finite-sample null sampling variance 1/(n_eff - 1);
    # enforce explicit 1/(n_eff - 1) lower bound even if caller supplies a smaller variance estimate.
    min_null_var = 1.0 / float(max(2, n_eff - 1))
    if trial_sharpe_variance is not None:
        if float(trial_sharpe_variance) < 0.0:
            raise ValueError(f"trial_sharpe_variance must be >= 0, got {trial_sharpe_variance}")
        var_sr = max(min_null_var, float(trial_sharpe_variance))
    else:
        var_sr = min_null_var
    sr0 = math.sqrt(var_sr) * z0_m

    warnings: list[str] = []
    denom_inner = 1.0 - g3 * sr_per + ((g4_raw - 1.0) / 4.0) * (sr_per * sr_per)
    if denom_inner <= 1e-12:
        denom_inner = 1e-12
        warnings.append("DSR_MOMENT_DENOM_FLOORED")

    z_dsr = ((sr_per - sr0) * math.sqrt(float(n_eff - 1))) / math.sqrt(denom_inner)
    dsr_val = float(norm.cdf(z_dsr))
    return DeflatedSharpeResult(
        n_obs=n_eff,
        m_trials=m_trials,
        periodic_sharpe=sr_per,
        periodic_benchmark_sr0=sr0,
        z_0_m=z0_m,
        skewness=g3,
        raw_kurtosis=g4_raw,
        excess_kurtosis=g4_exc,
        dsr_probability=dsr_val,
        z_score=z_dsr,
        status="OK",
        warnings=tuple(warnings),
    )


def compute_dsr_across_trial_scales(
    periodic_returns: Sequence[float],
    *,
    m_family: int,
    m_global: int,
    risk_free_rate_annual: float = 0.06,
    periods_per_year: float = 252.0,
    trial_sharpe_variance: float | None = None,
    effective_n_obs: int | None = None,
) -> dict[str, DeflatedSharpeResult]:
    """Evaluate periodic DSR explicitly at M=1, M=M_family, and M=M_global."""
    return {
        "m_single": compute_deflated_sharpe_ratio(
            periodic_returns,
            m_trials=1,
            risk_free_rate_annual=risk_free_rate_annual,
            periods_per_year=periods_per_year,
            trial_sharpe_variance=trial_sharpe_variance,
            effective_n_obs=effective_n_obs,
        ),
        "m_family": compute_deflated_sharpe_ratio(
            periodic_returns,
            m_trials=max(1, int(m_family)),
            risk_free_rate_annual=risk_free_rate_annual,
            periods_per_year=periods_per_year,
            trial_sharpe_variance=trial_sharpe_variance,
            effective_n_obs=effective_n_obs,
        ),
        "m_global": compute_deflated_sharpe_ratio(
            periodic_returns,
            m_trials=max(1, int(m_global)),
            risk_free_rate_annual=risk_free_rate_annual,
            periods_per_year=periods_per_year,
            trial_sharpe_variance=trial_sharpe_variance,
            effective_n_obs=effective_n_obs,
        ),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# Monte Carlo Bartlett HAC Calibration Check (i.i.d., MA(h-1), AR(1)+MA, Gaps)
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class HCCalibrationScenarioReport:
    scenario: str
    t_obs: int
    horizon_sessions: int
    n_replications: int
    seed: int
    naive_type1_rate: float
    hac_type1_rate: float
    nonov_type1_rate: float
    p_cons_type1_rate: float


def run_bartlett_hac_monte_carlo_calibration(
    *,
    scenarios: tuple[str, ...] = (
        "iid",
        "ma_h_minus_1",
        "ar1_05_plus_ma",
        "ma_with_8pct_gaps",
    ),
    t_sessions: int = 500,
    horizon_sessions: int = 20,
    n_replications: int = 400,
    alpha: float = 0.05,
    seed: int = 2026,
) -> tuple[HCCalibrationScenarioReport, ...]:
    """Empirically verify null false-positive control across autocorrelation & gap processes."""
    rng = np.random.default_rng(seed)
    reports: list[HCCalibrationScenarioReport] = []
    ma_len = max(1, horizon_sessions)

    for scen in scenarios:
        naive_rej = 0
        hac_rej = 0
        nonov_rej = 0
        cons_rej = 0
        n_ok = 0

        burn = 100
        total_len = t_sessions + burn + ma_len

        for _ in range(n_replications):
            eps = rng.standard_normal(total_len)
            if scen == "iid":
                series = eps[-t_sessions:]
            elif scen in ("ma_h_minus_1", "ma_with_8pct_gaps"):
                ma = np.convolve(eps, np.ones(ma_len) / math.sqrt(ma_len), mode="valid")
                series = ma[-t_sessions:]
            elif scen == "ar1_05_plus_ma":
                # Stationary AR(1) factor IC + overlapping MA(h-1) return noise structure
                ar = np.zeros(total_len, dtype=np.float64)
                for i in range(1, total_len):
                    ar[i] = 0.5 * ar[i - 1] + math.sqrt(0.75) * eps[i]
                ma = np.convolve(ar, np.ones(ma_len) / math.sqrt(ma_len), mode="valid")
                series = ma[-t_sessions:]
            else:
                raise ValueError(f"Unknown Monte Carlo calibration scenario: {scen!r}")

            vals: list[float | None] = [float(x) for x in series]
            if scen == "ma_with_8pct_gaps":
                n_drop = int(round(0.08 * t_sessions))
                drop_idx = set(int(i) for i in rng.choice(t_sessions, size=n_drop, replace=False))
                vals = [None if idx in drop_idx else v for idx, v in enumerate(vals)]

            hac_res = compute_bartlett_hac_mean_test(vals, horizon_sessions=horizon_sessions)
            nonov_res = compute_non_overlapping_ic_analysis(vals, horizon_sessions=horizon_sessions)

            if hac_res.status != "OK" or hac_res.p_value_hac is None:
                continue
            n_ok += 1

            assert hac_res.t_stat_iid is not None
            p_naive = float(2.0 * student_t.sf(abs(hac_res.t_stat_iid), df=max(1, hac_res.t_obs - 1)))
            if p_naive <= alpha:
                naive_rej += 1
            if hac_res.p_value_hac <= alpha:
                hac_rej += 1
            p_no = nonov_res.p_value_nonov if nonov_res.status == "OK" else None
            if p_no is not None and p_no <= alpha:
                nonov_rej += 1
            if p_no is not None and max(p_no, hac_res.p_value_hac) <= alpha:
                cons_rej += 1

        denom = float(max(1, n_ok))
        reports.append(
            HCCalibrationScenarioReport(
                scenario=scen,
                t_obs=t_sessions,
                horizon_sessions=horizon_sessions,
                n_replications=n_ok,
                seed=seed,
                naive_type1_rate=naive_rej / denom,
                hac_type1_rate=hac_rej / denom,
                nonov_type1_rate=nonov_rej / denom,
                p_cons_type1_rate=cons_rej / denom,
            )
        )

    return tuple(reports)
