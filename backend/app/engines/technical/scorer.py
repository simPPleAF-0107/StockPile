"""
ArthNex AI — Technical Scoring Engine

Scores stocks 0-100 based on weighted technical indicator signals.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


class TechnicalScorer:
    """Score a stock 0-100 based on technical indicators.

    Weights:
        Trend alignment: 25%
        Momentum: 25%
        Volume confirmation: 20%
        Volatility regime: 15%
        Price position: 15%
    """

    def __init__(
        self,
        trend_weight: float = 0.25,
        momentum_weight: float = 0.25,
        volume_weight: float = 0.20,
        volatility_weight: float = 0.15,
        position_weight: float = 0.15,
    ):
        self.weights = {
            "trend": trend_weight,
            "momentum": momentum_weight,
            "volume": volume_weight,
            "volatility": volatility_weight,
            "position": position_weight,
        }

    def _score_trend(self, row: pd.Series) -> tuple[float, list[str]]:
        """Score trend alignment (0-100)."""
        score = 50.0
        evidence = []

        close = row.get("close")
        sma50 = row.get("sma_50")
        sma200 = row.get("sma_200")
        sma20 = row.get("sma_20")
        st_dir = row.get("supertrend_direction")

        if pd.isna(close) or pd.isna(sma50) or pd.isna(sma200):
            return 50, ["Insufficient data for trend analysis"]

        # Golden cross / death cross
        if close > sma50 > sma200:
            score += 25
            evidence.append("Bullish alignment: Price > SMA50 > SMA200")
        elif close < sma50 < sma200:
            score -= 25
            evidence.append("Bearish alignment: Price < SMA50 < SMA200")

        # Short-term trend
        if not pd.isna(sma20) and close > sma20:
            score += 10
        elif not pd.isna(sma20) and close < sma20:
            score -= 10

        # Supertrend
        if not pd.isna(st_dir):
            if st_dir == 1:
                score += 10
                evidence.append("Supertrend bullish")
            else:
                score -= 10
                evidence.append("Supertrend bearish")

        # ADX trend strength
        adx = row.get("adx_14")
        if not pd.isna(adx):
            if adx > 25:
                # Strong trend amplifies the trend score direction
                if score > 50:
                    score += 5
                elif score < 50:
                    score -= 5

        return np.clip(score, 0, 100), evidence

    def _score_momentum(self, row: pd.Series) -> tuple[float, list[str]]:
        """Score momentum (0-100)."""
        score = 50.0
        evidence = []

        rsi = row.get("rsi_14")
        macd_h = row.get("macd_histogram")
        plus_di = row.get("plus_di")
        minus_di = row.get("minus_di")

        # RSI scoring
        if not pd.isna(rsi):
            if 50 <= rsi <= 65:
                score += 20
                evidence.append(f"RSI {rsi:.1f} — healthy bullish momentum")
            elif 65 < rsi <= 70:
                score += 10
                evidence.append(f"RSI {rsi:.1f} — approaching overbought")
            elif rsi > 70:
                score -= 10
                evidence.append(f"RSI {rsi:.1f} — overbought warning")
            elif 35 <= rsi < 50:
                score -= 5
                evidence.append(f"RSI {rsi:.1f} — weakening momentum")
            elif rsi < 30:
                score -= 15
                evidence.append(f"RSI {rsi:.1f} — oversold")

        # MACD scoring
        if not pd.isna(macd_h):
            if macd_h > 0:
                score += 15
                evidence.append("MACD histogram positive")
            else:
                score -= 15
                evidence.append("MACD histogram negative")

        # DI scoring
        if not pd.isna(plus_di) and not pd.isna(minus_di):
            if plus_di > minus_di:
                score += 10
            else:
                score -= 10

        return np.clip(score, 0, 100), evidence

    def _score_volume(self, row: pd.Series) -> tuple[float, list[str]]:
        """Score volume confirmation (0-100)."""
        score = 50.0
        evidence = []

        rvol = row.get("relative_volume_20d")
        if pd.isna(rvol):
            return 50, ["Volume data unavailable"]

        if rvol > 2.0:
            score += 30
            evidence.append(f"Volume {rvol:.1f}x average — very high participation")
        elif rvol > 1.5:
            score += 20
            evidence.append(f"Volume {rvol:.1f}x average — elevated participation")
        elif rvol > 1.0:
            score += 10
            evidence.append(f"Volume {rvol:.1f}x average — above normal")
        elif rvol < 0.5:
            score -= 20
            evidence.append(f"Volume {rvol:.1f}x average — very low participation")
        elif rvol < 0.7:
            score -= 10
            evidence.append(f"Volume {rvol:.1f}x average — below normal")

        return np.clip(score, 0, 100), evidence

    def _score_volatility(self, row: pd.Series) -> tuple[float, list[str]]:
        """Score volatility regime (0-100). Moderate is best."""
        score = 50.0
        evidence = []

        bw = row.get("bollinger_bandwidth")
        pctb = row.get("bollinger_pctb")

        if not pd.isna(bw):
            if bw < 0.03:
                score += 15  # Squeeze often precedes breakout
                evidence.append("Bollinger squeeze — potential breakout setup")
            elif 0.03 <= bw <= 0.08:
                score += 10
                evidence.append("Normal volatility range")
            elif bw > 0.15:
                score -= 15
                evidence.append("Extreme volatility — elevated risk")

        if not pd.isna(pctb):
            if 0.4 <= pctb <= 0.8:
                score += 10
                evidence.append("Price in upper Bollinger range — positive")
            elif pctb > 1.0:
                score -= 5
                evidence.append("Price above upper Bollinger — extended")
            elif pctb < 0.0:
                score -= 10
                evidence.append("Price below lower Bollinger — oversold or breakdown")

        return np.clip(score, 0, 100), evidence

    def _score_position(self, row: pd.Series) -> tuple[float, list[str]]:
        """Score price position relative to key levels (0-100)."""
        score = 50.0
        evidence = []

        pct_52h = row.get("pct_from_52w_high")
        pct_52l = row.get("pct_from_52w_low")

        if not pd.isna(pct_52h):
            if pct_52h > -0.05:
                score += 15
                evidence.append("Near 52-week high — strong")
            elif pct_52h < -0.30:
                score -= 15
                evidence.append("30%+ below 52-week high — significant decline")

        if not pd.isna(pct_52l):
            if pct_52l < 0.10:
                score -= 10
                evidence.append("Near 52-week low — potential value or danger")

        return np.clip(score, 0, 100), evidence

    def score(self, df: pd.DataFrame) -> dict:
        """Compute composite technical score.

        Args:
            df: DataFrame with technical indicators computed

        Returns:
            Dict with score, breakdown, and evidence
        """
        if len(df) < 50:
            return {
                "score": 0,
                "breakdown": {},
                "evidence": ["Insufficient data for scoring"],
                "data_quality": "INSUFFICIENT",
            }

        latest = df.iloc[-1]

        trend_score, trend_ev = self._score_trend(latest)
        momentum_score, momentum_ev = self._score_momentum(latest)
        volume_score, volume_ev = self._score_volume(latest)
        volatility_score, volatility_ev = self._score_volatility(latest)
        position_score, position_ev = self._score_position(latest)

        composite = (
            trend_score * self.weights["trend"]
            + momentum_score * self.weights["momentum"]
            + volume_score * self.weights["volume"]
            + volatility_score * self.weights["volatility"]
            + position_score * self.weights["position"]
        )

        return {
            "score": round(composite, 1),
            "breakdown": {
                "trend": {"score": round(trend_score, 1), "weight": self.weights["trend"]},
                "momentum": {"score": round(momentum_score, 1), "weight": self.weights["momentum"]},
                "volume": {"score": round(volume_score, 1), "weight": self.weights["volume"]},
                "volatility": {"score": round(volatility_score, 1), "weight": self.weights["volatility"]},
                "position": {"score": round(position_score, 1), "weight": self.weights["position"]},
            },
            "evidence": trend_ev + momentum_ev + volume_ev + volatility_ev + position_ev,
            "data_quality": "GOOD",
        }
