"""
StockPile — Phase 1 Stage 1.4 Cross-Sectional Factor Processor & Missingness Ledger

Implements Steps 5–12 of WS1 Section 5.1:
- Keeps raw values cleanly separated from clipped, ranked, z-scored, and neutralized vectors.
- Breadth gates (`N_valid >= 20` IC, `>= 25` quintiles) — never `N >= 2`.
- Non-degenerate variance checks (`nunique < 3` or `std <= 1e-12` -> `ZERO_VARIANCE`).
- MAD clipping (`median ± 5 * 1.4826 * MAD`, `[2.5%, 97.5%]` fallback when `MAD == 0`) BEFORE neutralization.
- Uniform ranks `(rank - 0.5) / N` in `(0, 1)` and cross-sectional Z-scores.
- Safe sector neutralization (`N_s >= 5`, pooling smaller sectors to `"OTHER"`) and optional
  sector + size OLS residualization (`N_valid >= num_cols + 15`).
- Tie-safe quantile labeling (`1..5`) without `pd.qcut` crashes.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Literal

import numpy as np
import pandas as pd

from .specs import MissingReason

NeutralizationMode = Literal["none", "sector_if_ge5", "sector_and_size_ols"]


@dataclass(frozen=True)
class ProcessedCrossSectionDate:
    """Immutable processed factor vectors and metadata for one trading session."""

    trading_date: date
    factor_code: str
    n_master: int
    n_eligible: int
    n_valid: int
    coverage_pct: float
    ties_fraction: float
    clipped_count: int
    sector_neutral_applied: bool
    ols_neutral_applied: bool
    zero_variance: bool
    low_breadth_ic: bool
    low_breadth_quintile: bool
    insufficient_quintiles: bool
    warnings: tuple[str, ...]
    missing_counts: dict[str, int]

    # Immutable value mappings keyed by instrument_id (never mutates caller raw dict)
    raw_values: dict[int, float]
    mad_clipped_values: dict[int, float]
    uniform_ranks: dict[int, float]
    z_scores: dict[int, float]
    neutralized_z_scores: dict[int, float]
    neutralized_ranks: dict[int, float]
    quintile_buckets: dict[int, int]


def _empty_missing_counts() -> dict[str, int]:
    return {r.value: 0 for r in MissingReason}


def _rank_0_1_and_ties(vals: np.ndarray) -> tuple[np.ndarray, float]:
    n = len(vals)
    s = pd.Series(vals, dtype=np.float64)
    ranks = s.rank(method="average").to_numpy(dtype=np.float64)
    uniform = (ranks - 0.5) / float(n)
    unique_count = int(s.nunique(dropna=True))
    ties_fraction = max(0.0, (float(n - unique_count) / float(n))) if n > 0 else 0.0
    return uniform, ties_fraction


def _zscore_vector(vals: np.ndarray) -> np.ndarray | None:
    if len(vals) < 2:
        return None
    std = float(np.std(vals, ddof=1))
    if not math.isfinite(std) or std <= 1e-12:
        return None
    mean = float(np.mean(vals))
    return (vals - mean) / std


def _assign_tie_safe_quintiles(uniform_ranks: np.ndarray) -> tuple[np.ndarray, bool]:
    """Map `(0, 1)` uniform ranks to `1..5` quantile labels safely under heavy ties."""
    buckets = np.clip(np.floor(uniform_ranks * 5.0).astype(int) + 1, 1, 5)
    distinct = len(set(buckets.tolist()))
    return buckets, distinct < 5


def process_cross_section_date(
    *,
    trading_date: date,
    factor_code: str,
    raw_by_instrument: dict[int, float | None],
    missing_reason_by_instrument: dict[int, MissingReason],
    sectors_by_instrument: dict[int, str | None],
    log_mcaps_by_instrument: dict[int, float | None] | None = None,
    n_master: int,
    n_eligible: int,
    neutralization_mode: NeutralizationMode = "none",
    ic_min_n: int = 20,
    quintile_min_n: int = 25,
) -> ProcessedCrossSectionDate:
    """Execute WS1 Section 5.1 Steps 5–12 cleanly for one cross-section date."""
    counts = _empty_missing_counts()
    for reason in missing_reason_by_instrument.values():
        counts[reason.value] += 1

    valid_iids: list[int] = []
    clean_raw: dict[int, float] = {}
    for iid in sorted(raw_by_instrument.keys()):
        raw_val = raw_by_instrument[iid]
        if raw_val is None:
            continue
        f_val = float(raw_val)
        if not math.isfinite(f_val):
            continue
        valid_iids.append(iid)
        clean_raw[iid] = f_val

    n_valid = len(valid_iids)
    coverage_pct = (float(n_valid) / float(n_eligible)) if n_eligible > 0 else 0.0
    warnings: list[str] = []
    low_breadth_ic = n_valid < ic_min_n
    low_breadth_quintile = n_valid < quintile_min_n
    if low_breadth_ic or low_breadth_quintile:
        warnings.append("LOW_CROSS_SECTIONAL_N")

    if n_valid == 0:
        return ProcessedCrossSectionDate(
            trading_date=trading_date,
            factor_code=factor_code,
            n_master=n_master,
            n_eligible=n_eligible,
            n_valid=0,
            coverage_pct=coverage_pct,
            ties_fraction=0.0,
            clipped_count=0,
            sector_neutral_applied=False,
            ols_neutral_applied=False,
            zero_variance=True,
            low_breadth_ic=True,
            low_breadth_quintile=True,
            insufficient_quintiles=True,
            warnings=tuple(warnings + ["ZERO_VARIANCE"]),
            missing_counts=counts,
            raw_values=clean_raw,
            mad_clipped_values={},
            uniform_ranks={},
            z_scores={},
            neutralized_z_scores={},
            neutralized_ranks={},
            quintile_buckets={},
        )

    vec = np.asarray([clean_raw[iid] for iid in valid_iids], dtype=np.float64)
    nunique = len(set(vec.tolist()))
    std_raw = float(np.std(vec, ddof=1)) if n_valid >= 2 else 0.0
    if nunique < 3 or not math.isfinite(std_raw) or std_raw <= 1e-12:
        warnings.append("ZERO_VARIANCE")
        return ProcessedCrossSectionDate(
            trading_date=trading_date,
            factor_code=factor_code,
            n_master=n_master,
            n_eligible=n_eligible,
            n_valid=n_valid,
            coverage_pct=coverage_pct,
            ties_fraction=1.0 if nunique <= 1 else 0.0,
            clipped_count=0,
            sector_neutral_applied=False,
            ols_neutral_applied=False,
            zero_variance=True,
            low_breadth_ic=low_breadth_ic,
            low_breadth_quintile=low_breadth_quintile,
            insufficient_quintiles=True,
            warnings=tuple(warnings),
            missing_counts=counts,
            raw_values=clean_raw,
            mad_clipped_values={},
            uniform_ranks={},
            z_scores={},
            neutralized_z_scores={},
            neutralized_ranks={},
            quintile_buckets={},
        )

    # Step 7: MAD clipping BEFORE neutralization
    median = float(np.median(vec))
    mad = float(np.median(np.abs(vec - median)))
    if mad > 1e-12:
        half_band = 5.0 * 1.4826 * mad
        lo, hi = median - half_band, median + half_band
    else:
        lo, hi = float(np.percentile(vec, 2.5)), float(np.percentile(vec, 97.5))
        warnings.append("MAD_ZERO_PERCENTILE_FALLBACK")

    clipped = np.clip(vec, lo, hi)
    clipped_count = int(np.sum((vec < lo) | (vec > hi)))
    clipped_map = {iid: float(v) for iid, v in zip(valid_iids, clipped)}

    # Check post-clip dispersion
    std_clip = float(np.std(clipped, ddof=1))
    if not math.isfinite(std_clip) or std_clip <= 1e-12:
        warnings.append("ZERO_VARIANCE_POST_CLIP")
        return ProcessedCrossSectionDate(
            trading_date=trading_date,
            factor_code=factor_code,
            n_master=n_master,
            n_eligible=n_eligible,
            n_valid=n_valid,
            coverage_pct=coverage_pct,
            ties_fraction=1.0,
            clipped_count=clipped_count,
            sector_neutral_applied=False,
            ols_neutral_applied=False,
            zero_variance=True,
            low_breadth_ic=low_breadth_ic,
            low_breadth_quintile=low_breadth_quintile,
            insufficient_quintiles=True,
            warnings=tuple(warnings),
            missing_counts=counts,
            raw_values=clean_raw,
            mad_clipped_values=clipped_map,
            uniform_ranks={},
            z_scores={},
            neutralized_z_scores={},
            neutralized_ranks={},
            quintile_buckets={},
        )

    # Step 8: Uniform rank & cross-sectional Z-score on clipped vector
    u_ranks, ties_frac = _rank_0_1_and_ties(clipped)
    if ties_frac > 0:
        warnings.append("TIES_PRESENT")
    z_vec = _zscore_vector(clipped)
    assert z_vec is not None

    uniform_map = {iid: float(u) for iid, u in zip(valid_iids, u_ranks)}
    z_map = {iid: float(z) for iid, z in zip(valid_iids, z_vec)}

    # Step 9: Exposure neutralization (strictly after MAD clipping)
    sector_neutral_applied = False
    ols_neutral_applied = False
    neut_z_map = dict(z_map)
    neut_rank_map = dict(uniform_map)

    if neutralization_mode in ("sector_if_ge5", "sector_and_size_ols"):
        raw_secs = [(sectors_by_instrument.get(iid) or "OTHER").strip() or "OTHER" for iid in valid_iids]
        sec_counts: dict[str, int] = {}
        for s_name in raw_secs:
            sec_counts[s_name] = sec_counts.get(s_name, 0) + 1

        pooled_secs = [s_name if sec_counts[s_name] >= 5 else "OTHER" for s_name in raw_secs]
        pooled_counts: dict[str, int] = {}
        for s_name in pooled_secs:
            pooled_counts[s_name] = pooled_counts.get(s_name, 0) + 1

        if len(pooled_counts) >= 2 and all(cnt >= 5 for cnt in pooled_counts.values()):
            if neutralization_mode == "sector_if_ge5":
                demeaned = np.empty_like(clipped)
                arr_secs = np.asarray(pooled_secs, dtype=object)
                for s_name in pooled_counts:
                    mask = arr_secs == s_name
                    group_vals = clipped[mask]
                    demeaned[mask] = group_vals - float(np.mean(group_vals))
                z_res = _zscore_vector(demeaned)
                if z_res is not None:
                    neut_z_map = {iid: float(z) for iid, z in zip(valid_iids, z_res)}
                    r_res, _ = _rank_0_1_and_ties(demeaned)
                    neut_rank_map = {iid: float(r) for iid, r in zip(valid_iids, r_res)}
                    sector_neutral_applied = True
                else:
                    warnings.append("ZERO_VARIANCE_POST_SECTOR_NEUTRAL")
            else:
                # sector_and_size_ols: fit [1, sector_dummies[:-1], ln(MCap_t)]
                log_mcap_list = [
                    log_mcaps_by_instrument.get(iid) if log_mcaps_by_instrument is not None else None
                    for iid in valid_iids
                ]
                sec_list = sorted(pooled_counts.keys())
                # num_cols = 1 (intercept) + (len(sec_list) - 1) dummies + 1 (ln_mcap)
                num_cols = len(sec_list) + 1
                if any(lm is None or not math.isfinite(lm) for lm in log_mcap_list) or n_valid < (num_cols + 15):
                    warnings.append("INSUFFICIENT_DOF_OLS")
                else:
                    lm_arr = np.asarray(log_mcap_list, dtype=np.float64)
                    cols = [np.ones(n_valid, dtype=np.float64)]
                    arr_secs = np.asarray(pooled_secs, dtype=object)
                    for s_name in sec_list[:-1]:
                        cols.append((arr_secs == s_name).astype(np.float64))
                    cols.append(lm_arr)
                    design_mat = np.column_stack(cols)
                    beta_ols, _, _, _ = np.linalg.lstsq(design_mat, clipped, rcond=None)
                    resid = clipped - (design_mat @ beta_ols)
                    z_res = _zscore_vector(resid)
                    if z_res is not None:
                        neut_z_map = {iid: float(z) for iid, z in zip(valid_iids, z_res)}
                        r_res, _ = _rank_0_1_and_ties(resid)
                        neut_rank_map = {iid: float(r) for iid, r in zip(valid_iids, r_res)}
                        sector_neutral_applied = True
                        ols_neutral_applied = True
                    else:
                        warnings.append("ZERO_VARIANCE_POST_OLS_NEUTRAL")
        else:
            warnings.append("SECTOR_NEUTRAL_SUPPRESSED")

    # Step 10: Tie-safe quantile buckets on active rank series
    active_ranks = np.asarray([neut_rank_map[iid] for iid in valid_iids], dtype=np.float64)
    buckets_arr, insufficient_q = _assign_tie_safe_quintiles(active_ranks)
    if insufficient_q:
        warnings.append("INSUFFICIENT_DISTINCT_QUINTILES")
    quintiles_map = {iid: int(b) for iid, b in zip(valid_iids, buckets_arr)}

    return ProcessedCrossSectionDate(
        trading_date=trading_date,
        factor_code=factor_code,
        n_master=n_master,
        n_eligible=n_eligible,
        n_valid=n_valid,
        coverage_pct=coverage_pct,
        ties_fraction=ties_frac,
        clipped_count=clipped_count,
        sector_neutral_applied=sector_neutral_applied,
        ols_neutral_applied=ols_neutral_applied,
        zero_variance=False,
        low_breadth_ic=low_breadth_ic,
        low_breadth_quintile=low_breadth_quintile,
        insufficient_quintiles=insufficient_q,
        warnings=tuple(warnings),
        missing_counts=counts,
        raw_values=clean_raw,
        mad_clipped_values=clipped_map,
        uniform_ranks=uniform_map,
        z_scores=z_map,
        neutralized_z_scores=neut_z_map,
        neutralized_ranks=neut_rank_map,
        quintile_buckets=quintiles_map,
    )
