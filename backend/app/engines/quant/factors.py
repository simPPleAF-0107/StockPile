"""
StockPile — Quantitative Factor Model & Strategies

Multi-factor model inspired by Fama-French, momentum, quality, and
low-volatility factors adapted for Indian equities.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def _safe_pct_rank(series: pd.Series) -> pd.Series:
    """Return cross-sectional percentile rank only when >= 2 finite values exist."""
    numeric = pd.to_numeric(series, errors="coerce")
    finite = numeric.where(np.isfinite(numeric))
    if int(finite.notna().sum()) < 2:
        return pd.Series(np.nan, index=series.index, dtype=float)
    return finite.rank(pct=True)


# ═══════════════════════════════════════════════════════════════════
# Factor Construction
# ═══════════════════════════════════════════════════════════════════


def compute_value_factor(df: pd.DataFrame) -> pd.Series:
    """Value factor: composite of book-to-market, earnings yield, FCF yield."""
    components: list[pd.Series] = []

    if "pb_ratio" in df.columns:
        pb = pd.to_numeric(df["pb_ratio"], errors="coerce")
        valid = pb.where((pb > 0) & np.isfinite(pb))
        components.append(_safe_pct_rank(1.0 / valid))

    if "pe_ratio" in df.columns:
        pe = pd.to_numeric(df["pe_ratio"], errors="coerce")
        valid = pe.where((pe > 0) & np.isfinite(pe))
        components.append(_safe_pct_rank(1.0 / valid))

    if "free_cash_flow" in df.columns and "market_cap" in df.columns:
        mcap = pd.to_numeric(df["market_cap"], errors="coerce")
        fcf = pd.to_numeric(df["free_cash_flow"], errors="coerce")
        valid_mask = mcap.notna() & np.isfinite(mcap) & (mcap > 0) & fcf.notna() & np.isfinite(fcf)
        fcf_yield = pd.Series(np.nan, index=df.index, dtype=float)
        fcf_yield[valid_mask] = fcf[valid_mask] / mcap[valid_mask]
        components.append(_safe_pct_rank(fcf_yield))

    if not components:
        return pd.Series(np.nan, index=df.index, dtype=float)
    return pd.concat(components, axis=1).mean(axis=1, skipna=True)


def compute_momentum_factor(
    df: pd.DataFrame,
    returns_12m_col: str = "return_252d",
    returns_1m_col: str = "return_20d",
) -> pd.Series:
    """Momentum factor: compounded 12-1 month momentum ((1+R12)/(1+R1) - 1)."""
    if returns_12m_col in df.columns and returns_1m_col in df.columns:
        r12 = pd.to_numeric(df[returns_12m_col], errors="coerce")
        r1 = pd.to_numeric(df[returns_1m_col], errors="coerce")
        valid = np.isfinite(r12) & np.isfinite(r1) & ((1.0 + r1) > 0)
        mom = pd.Series(np.nan, index=df.index, dtype=float)
        mom[valid] = (1.0 + r12[valid]) / (1.0 + r1[valid]) - 1.0
        return _safe_pct_rank(mom)
    if returns_12m_col in df.columns:
        return _safe_pct_rank(df[returns_12m_col])
    return pd.Series(np.nan, index=df.index, dtype=float)


def compute_quality_factor(df: pd.DataFrame) -> pd.Series:
    """Quality factor: cross-sectional rank across ROE, ROCE, operating margin, Piotroski."""
    components: list[pd.Series] = []
    for col in ("roe", "roce", "operating_margin", "piotroski_f_score"):
        if col in df.columns:
            components.append(_safe_pct_rank(df[col]))

    if not components:
        return pd.Series(np.nan, index=df.index, dtype=float)
    return pd.concat(components, axis=1).mean(axis=1, skipna=True)


def compute_low_volatility_factor(
    df: pd.DataFrame, vol_col: str = "volatility_60d"
) -> pd.Series:
    """Low volatility factor: inverse of realized volatility."""
    if vol_col in df.columns:
        vol = pd.to_numeric(df[vol_col], errors="coerce")
        valid = vol.where((vol > 0) & np.isfinite(vol))
        return _safe_pct_rank(1.0 / valid)
    return pd.Series(np.nan, index=df.index, dtype=float)


def compute_size_factor(
    df: pd.DataFrame, mcap_col: str = "market_cap"
) -> pd.Series:
    """Size factor: smaller companies ranked higher (SMB-inspired)."""
    if mcap_col in df.columns:
        mcap = pd.to_numeric(df[mcap_col], errors="coerce")
        valid = mcap.where((mcap > 0) & np.isfinite(mcap))
        return _safe_pct_rank(1.0 / valid)
    return pd.Series(np.nan, index=df.index, dtype=float)


@dataclass
class FactorScores:
    """Multi-factor scores for a cross-section of stocks."""

    value: pd.Series
    momentum: pd.Series
    quality: pd.Series
    low_volatility: pd.Series
    size: pd.Series
    composite: pd.Series
    weights: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    data_coverage: float = 0.0
    insufficient_evidence: bool = False
    missing_fields: list[str] = field(default_factory=list)
    data_quality: dict = field(default_factory=dict)


class MultiFactorModel:
    """Fama-French inspired multi-factor model for Indian equities.

    Default weights:
      Value: 25%, Momentum: 25%, Quality: 25%, Low Vol: 15%, Size: 10%
    """

    DEFAULT_WEIGHTS = {
        "value": 0.25,
        "momentum": 0.25,
        "quality": 0.25,
        "low_volatility": 0.15,
        "size": 0.10,
    }

    def __init__(
        self,
        weights: dict | None = None,
        min_weight_coverage: float = 0.50,
    ):
        raw_weights = weights if weights is not None else self.DEFAULT_WEIGHTS.copy()
        expected_keys = set(self.DEFAULT_WEIGHTS.keys())
        if set(raw_weights.keys()) != expected_keys:
            raise ValueError(f"Weights keys must match {sorted(expected_keys)}")
        for k, w in raw_weights.items():
            if isinstance(w, bool) or not isinstance(w, int | float) or not math.isfinite(w) or w < 0:
                raise ValueError(f"Invalid factor weight for {k!r}: {w!r}")
        total_w = sum(raw_weights.values())
        if total_w <= 0:
            raise ValueError("Sum of factor weights must be positive")
        self.weights = {k: float(v) / total_w for k, v in raw_weights.items()}
        self.min_weight_coverage = float(min_weight_coverage)

    def score(self, df: pd.DataFrame) -> FactorScores:
        """Compute factor scores for a DataFrame of stocks without silent 0.5 imputation."""
        warnings: list[str] = []
        if len(df) < 2:
            warnings.append("Cross-sectional ranking requires >= 2 valid instruments")

        value = compute_value_factor(df)
        momentum = compute_momentum_factor(df)
        quality = compute_quality_factor(df)
        low_vol = compute_low_volatility_factor(df)
        size = compute_size_factor(df)

        factor_map = {
            "value": value,
            "momentum": momentum,
            "quality": quality,
            "low_volatility": low_vol,
            "size": size,
        }
        factor_df = pd.DataFrame(factor_map, index=df.index)
        weight_vec = pd.Series(self.weights)

        valid_mask = factor_df.notna() & np.isfinite(factor_df)
        avail_weight = valid_mask.mul(weight_vec, axis=1).sum(axis=1)
        weighted_sum = factor_df.fillna(0.0).mul(weight_vec, axis=1).sum(axis=1)

        composite = pd.Series(np.nan, index=df.index, dtype=float)
        sufficient_rows = avail_weight >= self.min_weight_coverage
        composite[sufficient_rows] = weighted_sum[sufficient_rows] / avail_weight[sufficient_rows]

        missing_factors = [k for k, s in factor_map.items() if s.isna().all()]
        coverage = float(avail_weight.mean()) if len(df) > 0 else 0.0
        insufficient = len(df) < 2 or bool(composite.isna().all())
        if insufficient and len(df) >= 2:
            warnings.append("No stocks met minimum factor weight coverage for composite ranking")

        return FactorScores(
            value=value,
            momentum=momentum,
            quality=quality,
            low_volatility=low_vol,
            size=size,
            composite=composite,
            weights=self.weights.copy(),
            warnings=warnings,
            data_coverage=round(coverage, 4),
            insufficient_evidence=insufficient,
            missing_fields=missing_factors,
            data_quality={
                "universe_size": len(df),
                "scored_count": int(composite.notna().sum()),
                "mean_weight_coverage": round(coverage, 4),
            },
        )


# ═══════════════════════════════════════════════════════════════════
# Market Regime Detection
# ═══════════════════════════════════════════════════════════════════


class MarketRegime:
    """Classify current market regime using price and volatility data.

    Regimes: BULL, BEAR, SIDEWAYS, CRISIS
    """

    REGIMES = ["BULL", "BEAR", "SIDEWAYS", "CRISIS"]

    def detect(
        self,
        index_df: pd.DataFrame,
        vix_df: pd.DataFrame | None = None,
    ) -> dict:
        """Detect market regime from index (Nifty 50) data."""
        if index_df is None or len(index_df) < 200 or "close" not in index_df.columns:
            return {
                "regime": "UNKNOWN",
                "confidence": 0,
                "detail": "Insufficient data",
            }

        work = index_df.copy()
        if "date" in work.columns:
            work["_dt"] = pd.to_datetime(work["date"]).dt.normalize()
            work = work.sort_values("_dt", kind="mergesort").drop_duplicates(subset=["_dt"], keep="last")

        close = pd.to_numeric(work["close"], errors="coerce")
        if close.isna().iloc[-1] or not np.isfinite(close.iloc[-1]) or close.iloc[-1] <= 0:
            return {
                "regime": "UNKNOWN",
                "confidence": 0,
                "detail": "Latest index close is missing or non-positive",
            }

        sma_50 = close.rolling(50).mean()
        sma_200 = close.rolling(200).mean()
        price = float(close.iloc[-1])
        s50 = sma_50.iloc[-1]
        s200 = sma_200.iloc[-1]

        if pd.isna(s50) or pd.isna(s200) or s50 <= 0 or s200 <= 0:
            return {
                "regime": "UNKNOWN",
                "confidence": 0,
                "detail": "Moving average warmup contains missing or invalid values",
            }

        vol_20d = close.pct_change(fill_method=None).rolling(20).std() * np.sqrt(252)
        current_vol = vol_20d.iloc[-1]

        rolling_max = close.cummax()
        drawdown = (close - rolling_max) / rolling_max
        current_dd = float(drawdown.iloc[-1])

        regime = "SIDEWAYS"
        confidence = 0.5

        if current_dd < -0.20:
            regime = "CRISIS"
            confidence = 0.9
        elif price > s50 > s200 and (pd.isna(current_vol) or current_vol < 0.25):
            regime = "BULL"
            confidence = 0.8
        elif price < s50 < s200:
            regime = "BEAR"
            confidence = 0.75
        elif price > s200:
            regime = "BULL"
            confidence = 0.6
        elif price < s200:
            regime = "BEAR"
            confidence = 0.6

        if vix_df is not None and "close" in vix_df.columns and len(vix_df) > 0:
            vix_work = vix_df.copy()
            vix_stale = False
            if "date" in vix_work.columns and "_dt" in work.columns:
                vix_work["_dt"] = pd.to_datetime(vix_work["date"]).dt.normalize()
                vix_work = vix_work.sort_values("_dt", kind="mergesort")
                gap_days = (work["_dt"].iloc[-1] - vix_work["_dt"].iloc[-1]).days
                if gap_days > 5 or gap_days < 0:
                    vix_stale = True
            vix_level = pd.to_numeric(vix_work["close"], errors="coerce").iloc[-1]
            if not vix_stale and pd.notna(vix_level) and np.isfinite(vix_level) and vix_level > 0:
                if vix_level > 30:
                    regime = "CRISIS"
                    confidence = max(confidence, 0.85)
                elif vix_level > 22 and regime == "BULL":
                    confidence *= 0.7

        return {
            "regime": regime,
            "confidence": round(float(confidence), 2),
            "indicators": {
                "price_vs_sma50": round(price / float(s50) - 1, 4),
                "price_vs_sma200": round(price / float(s200) - 1, 4),
                "golden_cross": bool(s50 > s200),
                "volatility_20d": round(float(current_vol), 4) if pd.notna(current_vol) else None,
                "current_drawdown": round(current_dd, 4),
            },
        }

    def get_regime_weights(self, regime: str) -> dict:
        """Adjust analysis weights based on market regime."""
        if regime == "CRISIS":
            return {
                "fundamental": 0.25,
                "technical": 0.15,
                "ml": 0.15,
                "sentiment": 0.15,
                "quality": 0.30,
            }
        if regime == "BEAR":
            return {
                "fundamental": 0.35,
                "technical": 0.20,
                "ml": 0.15,
                "sentiment": 0.10,
                "quality": 0.20,
            }
        return {
            "fundamental": 0.30,
            "technical": 0.25,
            "ml": 0.20,
            "sentiment": 0.10,
            "quality": 0.15,
        }


# ═══════════════════════════════════════════════════════════════════
# Momentum Strategies
# ═══════════════════════════════════════════════════════════════════


class MomentumStrategy:
    """Cross-sectional and time-series momentum strategies."""

    @staticmethod
    def cross_sectional_momentum(
        returns_df: pd.DataFrame,
        lookback: int = 252,
        skip_recent: int = 21,
        top_pct: float = 0.20,
        input_type: Literal["wealth_index", "price", "cumulative_returns", "daily_returns"] = "wealth_index",
    ) -> pd.Series:
        """Rank stocks by past ex-recent-month returns (1.0 = strongest).

        Args:
            returns_df: DataFrame indexed chronologically per stock column.
            lookback: Total lookback period in sessions.
            skip_recent: Trailing sessions to skip (>= 0).
            top_pct: Fraction of top stocks to keep (0 < top_pct <= 1.0).
            input_type: Explicit interpretation of `returns_df` values.
        """
        if returns_df is None or returns_df.empty:
            return pd.Series(dtype=float)
        if skip_recent < 0 or lookback <= skip_recent + 1:
            raise ValueError("Require skip_recent >= 0 and lookback > skip_recent + 1")
        if not (0.0 < top_pct <= 1.0):
            raise ValueError("top_pct must lie in (0, 1]")
        if len(returns_df) < lookback:
            return pd.Series(dtype=float)

        end_idx = -(skip_recent + 1)
        start_idx = -lookback

        if input_type in ("wealth_index", "price"):
            start_vals = pd.to_numeric(returns_df.iloc[start_idx], errors="coerce")
            end_vals = pd.to_numeric(returns_df.iloc[end_idx], errors="coerce")
            valid = np.isfinite(start_vals) & np.isfinite(end_vals) & (start_vals > 0) & (end_vals > 0)
            mom = pd.Series(np.nan, index=returns_df.columns, dtype=float)
            mom[valid] = end_vals[valid] / start_vals[valid] - 1.0
        elif input_type == "cumulative_returns":
            start_vals = 1.0 + pd.to_numeric(returns_df.iloc[start_idx], errors="coerce")
            end_vals = 1.0 + pd.to_numeric(returns_df.iloc[end_idx], errors="coerce")
            valid = np.isfinite(start_vals) & np.isfinite(end_vals) & (start_vals > 0) & (end_vals > 0)
            mom = pd.Series(np.nan, index=returns_df.columns, dtype=float)
            mom[valid] = end_vals[valid] / start_vals[valid] - 1.0
        elif input_type == "daily_returns":
            end_slice = len(returns_df) - skip_recent
            start_slice = len(returns_df) - lookback + 1
            window = returns_df.iloc[start_slice:end_slice].apply(pd.to_numeric, errors="coerce")
            valid_cols = window.notna().all(axis=0) & ((1.0 + window) > 0).all(axis=0)
            mom = pd.Series(np.nan, index=returns_df.columns, dtype=float)
            if valid_cols.any():
                mom[valid_cols] = (1.0 + window.loc[:, valid_cols]).prod(axis=0) - 1.0
        else:
            raise ValueError(f"Unsupported input_type: {input_type!r}")

        ranks = _safe_pct_rank(mom)
        valid_ranks = ranks.dropna()
        if valid_ranks.empty:
            return pd.Series(dtype=float)
        if top_pct < 1.0:
            return valid_ranks[valid_ranks >= (1.0 - top_pct)]
        return ranks

    @staticmethod
    def time_series_momentum(
        close: pd.Series,
        lookback: int = 252,
    ) -> str:
        """Time-series (trend-following) momentum for a single stock."""
        if lookback <= 0 or close is None or len(close) < lookback:
            return "INSUFFICIENT_DATA"

        start_val = pd.to_numeric(close.iloc[-lookback], errors="coerce")
        end_val = pd.to_numeric(close.iloc[-1], errors="coerce")
        if (
            pd.isna(start_val)
            or pd.isna(end_val)
            or not np.isfinite(start_val)
            or not np.isfinite(end_val)
            or start_val <= 0
        ):
            return "INSUFFICIENT_DATA"

        past_return = float(end_val / start_val - 1.0)
        if past_return > 0.05:
            return "LONG"
        if past_return < -0.05:
            return "SHORT_SIGNAL"
        return "FLAT"


# ═══════════════════════════════════════════════════════════════════
# Mean Reversion
# ═══════════════════════════════════════════════════════════════════


class MeanReversionAnalyzer:
    """Statistical mean-reversion analysis."""

    @staticmethod
    def z_score(close: pd.Series, period: int = 50) -> pd.Series:
        """Z-score of price relative to rolling mean."""
        mean = close.rolling(period).mean()
        std = close.rolling(period).std()
        return (close - mean) / std.replace(0, np.nan)

    @staticmethod
    def half_life(close: pd.Series) -> float | None:
        """Estimate Ornstein-Uhlenbeck mean-reversion half-life via intercept OLS."""
        if close is None or len(close) < 60:
            return None

        vals = pd.to_numeric(close, errors="coerce").dropna().to_numpy(dtype=float)
        if len(vals) < 60 or np.any(~np.isfinite(vals)) or np.any(vals <= 0):
            return None

        y = np.log(vals)
        y_lag = y[:-1]
        dy = np.diff(y)

        var_lag = float(np.var(y_lag))
        if var_lag <= 1e-12:
            return None

        # OLS with intercept: dy = alpha + beta * y_lag + eps
        y_lag_centered = y_lag - float(np.mean(y_lag))
        dy_centered = dy - float(np.mean(dy))
        beta = float(np.sum(y_lag_centered * dy_centered) / np.sum(y_lag_centered**2))

        if not (-1.0 < beta < 0.0):
            return None

        half_life_days = -np.log(2.0) / np.log(1.0 + beta)
        return float(half_life_days)
