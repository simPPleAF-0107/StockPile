"""
StockPile — Technical Scoring Engine

Canonical scoring rules shared with TechnicalAnalyzer across trend,
momentum, directional volume, volatility regime, and price position.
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

    @staticmethod
    def _first_valid(row: pd.Series, *keys: str) -> float | None:
        for key in keys:
            if key in row.index:
                val = row.get(key)
                if pd.notna(val):
                    return float(val)
        return None

    def _score_trend(self, row: pd.Series) -> tuple[float, list[str]]:
        """Score trend alignment (0-100)."""
        score = 50.0
        evidence: list[str] = []

        close = self._first_valid(row, "close")
        sma50 = self._first_valid(row, "sma_50")
        sma200 = self._first_valid(row, "sma_200")
        sma20 = self._first_valid(row, "sma_20")
        st_dir = self._first_valid(row, "supertrend_direction")

        if close is None or sma50 is None:
            return 50.0, ["Insufficient data for trend analysis"]

        if sma200 is not None:
            if close > sma50 > sma200:
                score += 25.0
                evidence.append("Bullish alignment: Price > SMA50 > SMA200")
            elif close < sma50 < sma200:
                score -= 25.0
                evidence.append("Bearish alignment: Price < SMA50 < SMA200")
        elif sma20 is not None:
            if close > sma20 > sma50:
                score += 15.0
                evidence.append("Medium-term bullish alignment: Price > SMA20 > SMA50 (200-SMA unavailable)")
            elif close < sma20 < sma50:
                score -= 15.0
                evidence.append("Medium-term bearish alignment: Price < SMA20 < SMA50 (200-SMA unavailable)")

        if sma20 is not None and close > sma20:
            score += 10.0
        elif sma20 is not None and close < sma20:
            score -= 10.0

        if st_dir is not None:
            if st_dir > 0:
                score += 10.0
                evidence.append("Supertrend bullish")
            else:
                score -= 10.0
                evidence.append("Supertrend bearish")

        adx_val = self._first_valid(row, "adx_14")
        if adx_val is not None and adx_val > 25:
            if score > 50:
                score += 5.0
            elif score < 50:
                score -= 5.0

        return float(np.clip(score, 0.0, 100.0)), evidence

    def _score_momentum(self, row: pd.Series) -> tuple[float, list[str]]:
        """Score momentum (0-100)."""
        score = 50.0
        evidence: list[str] = []

        rsi_val = self._first_valid(row, "rsi_14")
        macd_h = self._first_valid(row, "macd_histogram")
        plus_di = self._first_valid(row, "plus_di")
        minus_di = self._first_valid(row, "minus_di")

        if rsi_val is not None:
            if 50 <= rsi_val <= 65:
                score += 20.0
                evidence.append(f"RSI {rsi_val:.1f} — healthy bullish momentum")
            elif 65 < rsi_val <= 70:
                score += 10.0
                evidence.append(f"RSI {rsi_val:.1f} — approaching overbought")
            elif rsi_val > 70:
                score -= 10.0
                evidence.append(f"RSI {rsi_val:.1f} — overbought warning")
            elif 30 <= rsi_val < 50:
                score -= 5.0
                evidence.append(f"RSI {rsi_val:.1f} — weakening momentum")
            else:  # rsi_val < 30
                score -= 15.0
                evidence.append(f"RSI {rsi_val:.1f} — oversold")

        if macd_h is not None:
            if macd_h > 0:
                score += 15.0
                evidence.append("MACD histogram positive")
            else:
                score -= 15.0
                evidence.append("MACD histogram negative")

        if plus_di is not None and minus_di is not None:
            if plus_di > minus_di:
                score += 10.0
            else:
                score -= 10.0

        return float(np.clip(score, 0.0, 100.0)), evidence

    def _score_volume(self, row: pd.Series) -> tuple[float, list[str]]:
        """Score directional volume confirmation (0-100)."""
        score = 50.0
        evidence: list[str] = []

        rvol = self._first_valid(row, "relative_volume_20d")
        if rvol is None:
            return 50.0, ["Volume data unavailable"]

        # Determine directional bias so high-volume selloffs are never rewarded
        close = self._first_valid(row, "close")
        prev_close = self._first_valid(row, "prev_close")
        sma50 = self._first_valid(row, "sma_50")
        st_dir = self._first_valid(row, "supertrend_direction")

        is_bullish = False
        is_bearish = False
        if close is not None and prev_close is not None:
            is_bullish = close > prev_close
            is_bearish = close < prev_close
        if st_dir is not None:
            if st_dir > 0 and (close is None or sma50 is None or close >= sma50):
                is_bullish = True
                is_bearish = False
            elif st_dir < 0 and (close is None or sma50 is None or close <= sma50):
                is_bearish = True
                is_bullish = False

        if rvol > 2.0:
            if is_bullish:
                score += 30.0
                evidence.append(f"Volume {rvol:.1f}x average — strong bullish participation")
            elif is_bearish:
                score -= 20.0
                evidence.append(f"Volume {rvol:.1f}x average — heavy distribution")
            else:
                evidence.append(f"Volume {rvol:.1f}x average — elevated neutral activity")
        elif rvol > 1.5:
            if is_bullish:
                score += 20.0
                evidence.append(f"Volume {rvol:.1f}x average — elevated bullish participation")
            elif is_bearish:
                score -= 10.0
                evidence.append(f"Volume {rvol:.1f}x average — elevated selling pressure")
            else:
                evidence.append(f"Volume {rvol:.1f}x average — elevated neutral activity")
        elif rvol > 1.0 and is_bullish:
            score += 10.0
            evidence.append(f"Volume {rvol:.1f}x average — supportive participation")
        elif rvol < 0.5:
            score -= 20.0
            evidence.append(f"Volume {rvol:.1f}x average — very low participation")
        elif rvol < 0.7:
            score -= 10.0
            evidence.append(f"Volume {rvol:.1f}x average — below normal")

        return float(np.clip(score, 0.0, 100.0)), evidence

    def _score_volatility(self, row: pd.Series) -> tuple[float, list[str]]:
        """Score volatility regime (0-100)."""
        score = 50.0
        evidence: list[str] = []

        bw = self._first_valid(row, "bb_bandwidth", "bollinger_bandwidth")
        pctb = self._first_valid(row, "bb_percent_b", "bollinger_pctb")

        if bw is not None:
            if bw < 0.03:
                score += 15.0
                evidence.append("Bollinger squeeze — potential breakout setup")
            elif 0.03 <= bw <= 0.08:
                score += 10.0
                evidence.append("Normal volatility range")
            elif bw > 0.15:
                score -= 15.0
                evidence.append("Extreme volatility — elevated risk")

        if pctb is not None:
            if 0.4 <= pctb <= 0.8:
                score += 10.0
                evidence.append("Price in upper Bollinger range — positive")
            elif pctb > 1.0:
                score -= 5.0
                evidence.append("Price above upper Bollinger — extended")
            elif pctb < 0.0:
                score -= 10.0
                evidence.append("Price below lower Bollinger — oversold or breakdown")

        return float(np.clip(score, 0.0, 100.0)), evidence

    def _score_position(self, row: pd.Series) -> tuple[float, list[str]]:
        """Score price position relative to 52-week levels or Bollinger bounds (0-100)."""
        score = 50.0
        evidence: list[str] = []

        pct_52h = self._first_valid(row, "pct_from_52w_high")
        pct_52l = self._first_valid(row, "pct_from_52w_low")

        if pct_52h is not None:
            if pct_52h > -0.05:
                score += 15.0
                evidence.append("Near 52-week high — strong")
            elif pct_52h < -0.30:
                score -= 15.0
                evidence.append("30%+ below 52-week high — significant decline")

        if pct_52l is not None and pct_52l < 0.10:
            score -= 10.0
            evidence.append("Near 52-week low — elevated downside risk")

        if pct_52h is None and pct_52l is None:
            pctb = self._first_valid(row, "bb_percent_b", "bollinger_pctb")
            if pctb is not None:
                if pctb > 1.0:
                    score = 35.0
                    evidence.append("Extended above upper Bollinger band")
                elif pctb < 0.0:
                    score = 45.0
                    evidence.append("Below lower Bollinger band")

        return float(np.clip(score, 0.0, 100.0)), evidence

    def score(self, df: pd.DataFrame) -> dict:
        """Compute composite technical score."""
        if df is None or len(df) < 50:
            return {
                "score": 0.0,
                "breakdown": {},
                "evidence": ["Insufficient data for scoring"],
                "data_quality": "INSUFFICIENT",
                "warnings": ["Insufficient price history (< 50 rows)"],
                "missing_fields": [],
            }

        work = df.copy()
        if (
            "pct_from_52w_high" not in work.columns
            and len(work) >= 252
            and {"close", "high", "low"}.issubset(work.columns)
        ):
            high_252 = work["high"].rolling(252, min_periods=252).max()
            low_252 = work["low"].rolling(252, min_periods=252).min()
            work["pct_from_52w_high"] = (work["close"] - high_252) / high_252.replace(0, np.nan)
            work["pct_from_52w_low"] = (work["close"] - low_252) / low_252.replace(0, np.nan)

        latest = work.iloc[-1].copy()
        if "close" in work.columns and len(work) >= 2:
            latest["prev_close"] = work["close"].iloc[-2]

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

        missing_fields = [
            col
            for col in ("sma_200", "pct_from_52w_high", "pct_from_52w_low")
            if self._first_valid(latest, col) is None
        ]
        warnings = []
        if "sma_200" in missing_fields:
            warnings.append("200-day SMA unavailable; trend uses shorter history")

        return {
            "score": round(float(composite), 1),
            "breakdown": {
                "trend": {"score": round(trend_score, 1), "weight": self.weights["trend"]},
                "momentum": {"score": round(momentum_score, 1), "weight": self.weights["momentum"]},
                "volume": {"score": round(volume_score, 1), "weight": self.weights["volume"]},
                "volatility": {"score": round(volatility_score, 1), "weight": self.weights["volatility"]},
                "position": {"score": round(position_score, 1), "weight": self.weights["position"]},
            },
            "evidence": trend_ev + momentum_ev + volume_ev + volatility_ev + position_ev,
            "data_quality": "GOOD",
            "warnings": warnings,
            "missing_fields": missing_fields,
        }
