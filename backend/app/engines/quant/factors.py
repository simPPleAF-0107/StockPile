"""
ArthNex AI — Quantitative Factor Model & Strategies

Institutional-grade multi-factor model inspired by Fama-French,
momentum, quality, and low-volatility factors adapted for Indian equities.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════
# Factor Construction
# ═══════════════════════════════════════════════════════════════════


def compute_value_factor(df: pd.DataFrame) -> pd.Series:
    """Value factor: composite of book-to-market, earnings yield, FCF yield.

    Higher values → more undervalued.
    """
    scores = pd.Series(0.0, index=df.index)
    count = pd.Series(0, index=df.index)

    # Book-to-market (inverse of P/B)
    if "pb_ratio" in df.columns:
        pb = df["pb_ratio"]
        valid = pb.notna() & (pb > 0)
        bm = 1 / pb
        scores[valid] += bm[valid].rank(pct=True)
        count[valid] += 1

    # Earnings yield (inverse of P/E)
    if "pe_ratio" in df.columns:
        pe = df["pe_ratio"]
        valid = pe.notna() & (pe > 0)
        ey = 1 / pe
        scores[valid] += ey[valid].rank(pct=True)
        count[valid] += 1

    # FCF yield
    if "free_cash_flow" in df.columns and "market_cap" in df.columns:
        mcap = df["market_cap"]
        fcf = df["free_cash_flow"]
        valid = mcap.notna() & (mcap > 0) & fcf.notna()
        fcf_yield = fcf / mcap
        scores[valid] += fcf_yield[valid].rank(pct=True)
        count[valid] += 1

    return scores / count.replace(0, np.nan)


def compute_momentum_factor(
    df: pd.DataFrame,
    returns_12m_col: str = "return_252d",
    returns_1m_col: str = "return_20d",
) -> pd.Series:
    """Momentum factor: 12-1 month momentum (skip most recent month).

    Classic Jegadeesh-Titman momentum adapted for Indian market.
    """
    if returns_12m_col in df.columns and returns_1m_col in df.columns:
        # 12-1 month momentum (remove recent month to avoid reversal)
        mom = df[returns_12m_col] - df[returns_1m_col]
        return mom.rank(pct=True)
    elif returns_12m_col in df.columns:
        return df[returns_12m_col].rank(pct=True)
    return pd.Series(np.nan, index=df.index)


def compute_quality_factor(df: pd.DataFrame) -> pd.Series:
    """Quality factor: ROE stability, earnings consistency, low accruals."""
    scores = pd.Series(0.0, index=df.index)
    count = pd.Series(0, index=df.index)

    if "roe" in df.columns:
        valid = df["roe"].notna()
        scores[valid] += df["roe"][valid].rank(pct=True)
        count[valid] += 1

    if "roce" in df.columns:
        valid = df["roce"].notna()
        scores[valid] += df["roce"][valid].rank(pct=True)
        count[valid] += 1

    if "operating_margin" in df.columns:
        valid = df["operating_margin"].notna()
        scores[valid] += df["operating_margin"][valid].rank(pct=True)
        count[valid] += 1

    if "piotroski_f_score" in df.columns:
        valid = df["piotroski_f_score"].notna()
        scores[valid] += (df["piotroski_f_score"][valid] / 9)
        count[valid] += 1

    return scores / count.replace(0, np.nan)


def compute_low_volatility_factor(
    df: pd.DataFrame, vol_col: str = "volatility_60d"
) -> pd.Series:
    """Low volatility factor: inverse of realized volatility.

    Lower volatility → higher factor score.
    """
    if vol_col in df.columns:
        vol = df[vol_col]
        valid = vol.notna() & (vol > 0)
        inv_vol = 1 / vol
        result = pd.Series(np.nan, index=df.index)
        result[valid] = inv_vol[valid].rank(pct=True)
        return result
    return pd.Series(np.nan, index=df.index)


def compute_size_factor(
    df: pd.DataFrame, mcap_col: str = "market_cap"
) -> pd.Series:
    """Size factor: smaller companies ranked higher (SMB-inspired)."""
    if mcap_col in df.columns:
        valid = df[mcap_col].notna() & (df[mcap_col] > 0)
        result = pd.Series(np.nan, index=df.index)
        result[valid] = (1 / df[mcap_col][valid]).rank(pct=True)
        return result
    return pd.Series(np.nan, index=df.index)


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

    def __init__(self, weights: Optional[dict] = None):
        self.weights = weights or self.DEFAULT_WEIGHTS.copy()

    def score(self, df: pd.DataFrame) -> FactorScores:
        """Compute factor scores for a DataFrame of stocks.

        Args:
            df: Cross-sectional data with fundamental + price columns.
                Each row is one stock. Must have columns matching factor
                computation functions.

        Returns:
            FactorScores with individual factor and composite scores.
        """
        value = compute_value_factor(df)
        momentum = compute_momentum_factor(df)
        quality = compute_quality_factor(df)
        low_vol = compute_low_volatility_factor(df)
        size = compute_size_factor(df)

        composite = (
            self.weights["value"] * value.fillna(0.5)
            + self.weights["momentum"] * momentum.fillna(0.5)
            + self.weights["quality"] * quality.fillna(0.5)
            + self.weights["low_volatility"] * low_vol.fillna(0.5)
            + self.weights["size"] * size.fillna(0.5)
        )

        return FactorScores(
            value=value,
            momentum=momentum,
            quality=quality,
            low_volatility=low_vol,
            size=size,
            composite=composite,
            weights=self.weights,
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
        vix_df: Optional[pd.DataFrame] = None,
    ) -> dict:
        """Detect market regime from index (Nifty 50) data.

        Args:
            index_df: Index OHLCV with 'close' and 'date' columns
            vix_df: Optional India VIX data

        Returns:
            dict with regime, confidence, indicators
        """
        if len(index_df) < 200:
            return {
                "regime": "UNKNOWN",
                "confidence": 0,
                "detail": "Insufficient data",
            }

        close = index_df["close"]

        # Trend indicators
        sma_50 = close.rolling(50).mean()
        sma_200 = close.rolling(200).mean()
        price = close.iloc[-1]
        s50 = sma_50.iloc[-1]
        s200 = sma_200.iloc[-1]

        # Volatility
        returns_20d = close.pct_change(20)
        vol_20d = close.pct_change().rolling(20).std() * np.sqrt(252)
        current_vol = vol_20d.iloc[-1]

        # Drawdown
        rolling_max = close.cummax()
        drawdown = (close - rolling_max) / rolling_max
        current_dd = drawdown.iloc[-1]

        # Determine regime
        regime = "SIDEWAYS"
        confidence = 0.5

        if current_dd < -0.20:
            regime = "CRISIS"
            confidence = 0.9
        elif price > s50 > s200 and current_vol < 0.25:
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

        # VIX override
        if vix_df is not None and "close" in vix_df.columns and len(vix_df) > 0:
            vix_level = vix_df["close"].iloc[-1]
            if vix_level > 30:
                regime = "CRISIS"
                confidence = max(confidence, 0.85)
            elif vix_level > 22:
                if regime == "BULL":
                    confidence *= 0.7  # Reduce confidence in bull during high VIX

        return {
            "regime": regime,
            "confidence": round(confidence, 2),
            "indicators": {
                "price_vs_sma50": round(price / s50 - 1, 4) if s50 else None,
                "price_vs_sma200": round(price / s200 - 1, 4) if s200 else None,
                "golden_cross": bool(s50 > s200) if s50 and s200 else None,
                "volatility_20d": round(current_vol, 4) if pd.notna(current_vol) else None,
                "current_drawdown": round(current_dd, 4),
            },
        }

    def get_regime_weights(self, regime: str) -> dict:
        """Adjust analysis weights based on market regime.

        In CRISIS: increase risk weight, decrease technical weight.
        In BULL: standard weights.
        In BEAR: increase fundamental/cash weight.
        """
        if regime == "CRISIS":
            return {
                "fundamental": 0.25,
                "technical": 0.15,
                "ml": 0.15,
                "sentiment": 0.15,
                "quality": 0.30,
            }
        elif regime == "BEAR":
            return {
                "fundamental": 0.35,
                "technical": 0.20,
                "ml": 0.15,
                "sentiment": 0.10,
                "quality": 0.20,
            }
        elif regime == "BULL":
            return {
                "fundamental": 0.30,
                "technical": 0.25,
                "ml": 0.20,
                "sentiment": 0.10,
                "quality": 0.15,
            }
        else:  # SIDEWAYS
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
    ) -> pd.Series:
        """Rank stocks by past returns, select top quintile.

        Args:
            returns_df: DataFrame with cumulative returns per stock
            lookback: Total lookback period (trading days)
            skip_recent: Skip recent days (avoid short-term reversal)
            top_pct: Fraction of stocks to select

        Returns:
            Series with momentum rank scores (1 = strongest)
        """
        if returns_df.empty:
            return pd.Series(dtype=float)

        mom = returns_df.iloc[-skip_recent] / returns_df.iloc[-lookback] - 1
        return mom.rank(ascending=False, pct=True)

    @staticmethod
    def time_series_momentum(
        close: pd.Series,
        lookback: int = 252,
    ) -> str:
        """Time-series (trend-following) momentum for a single stock.

        Returns: 'LONG', 'FLAT', or 'SHORT_SIGNAL' (no actual shorting)
        """
        if len(close) < lookback:
            return "INSUFFICIENT_DATA"

        past_return = close.iloc[-1] / close.iloc[-lookback] - 1

        if past_return > 0.05:
            return "LONG"
        elif past_return < -0.05:
            return "SHORT_SIGNAL"  # For awareness only — no actual shorting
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
    def half_life(close: pd.Series) -> Optional[float]:
        """Estimate mean-reversion half-life using OLS on lagged spread.

        Uses Ornstein-Uhlenbeck process approximation.
        Returns half-life in trading days, or None if non-mean-reverting.
        """
        if len(close) < 60:
            return None

        log_price = np.log(close.values)
        spread = log_price - np.mean(log_price)
        lagged = spread[:-1]
        delta = np.diff(spread)

        if len(lagged) == 0 or np.std(lagged) == 0:
            return None

        # OLS: delta = beta * lagged + epsilon
        beta = np.sum(lagged * delta) / np.sum(lagged**2)

        if beta >= 0:
            return None  # Not mean-reverting

        half_life = -np.log(2) / beta
        return float(half_life)
