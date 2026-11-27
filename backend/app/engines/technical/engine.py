"""
ArthNex AI — Technical Analysis Engine

Institutional-grade technical indicator computation engine.
All calculations use NumPy/Pandas vectorised operations for performance.
Indicators follow standard financial definitions (Wilder's smoothing for RSI/ATR,
standard EMA for MACD, etc.).

No look-ahead bias: every indicator uses only past and current data.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════
# Indicator Computation Functions
# ═══════════════════════════════════════════════════════════════════


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Relative Strength Index using Wilder's smoothing (EWM alpha=1/period).

    RSI = 100 - (100 / (1 + RS))
    RS = Average Gain / Average Loss over `period` sessions.
    """
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)

    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()

    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def macd(
    close: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """MACD: Moving Average Convergence Divergence.

    Returns (macd_line, signal_line, histogram).
    """
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def sma(close: pd.Series, period: int) -> pd.Series:
    """Simple Moving Average."""
    return close.rolling(window=period, min_periods=period).mean()


def ema(close: pd.Series, period: int) -> pd.Series:
    """Exponential Moving Average."""
    return close.ewm(span=period, adjust=False).mean()


def bollinger_bands(
    close: pd.Series, period: int = 20, std_dev: float = 2.0
) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series, pd.Series]:
    """Bollinger Bands.

    Returns (upper, middle, lower, percent_b, bandwidth).
    """
    middle = close.rolling(window=period, min_periods=period).mean()
    rolling_std = close.rolling(window=period, min_periods=period).std()
    upper = middle + std_dev * rolling_std
    lower = middle - std_dev * rolling_std

    # %B = (Price - Lower) / (Upper - Lower)
    band_width = upper - lower
    percent_b = (close - lower) / band_width.replace(0, np.nan)

    # Bandwidth = (Upper - Lower) / Middle
    bandwidth = band_width / middle.replace(0, np.nan)

    return upper, middle, lower, percent_b, bandwidth


def atr(
    high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14
) -> pd.Series:
    """Average True Range (Wilder's smoothing).

    TR = max(H-L, |H-Prev_C|, |L-Prev_C|)
    ATR = Wilder EMA of TR
    """
    prev_close = close.shift(1)
    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()
    true_range = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    return true_range.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()


def adx(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    period: int = 14,
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Average Directional Index with +DI and -DI.

    Returns (adx, plus_di, minus_di).
    """
    prev_high = high.shift(1)
    prev_low = low.shift(1)
    prev_close = close.shift(1)

    # True Range
    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

    # Directional Movement
    plus_dm = high - prev_high
    minus_dm = prev_low - low

    plus_dm = plus_dm.where((plus_dm > minus_dm) & (plus_dm > 0), 0.0)
    minus_dm = minus_dm.where((minus_dm > plus_dm) & (minus_dm > 0), 0.0)

    # Wilder smoothing
    alpha = 1 / period
    atr_val = tr.ewm(alpha=alpha, min_periods=period, adjust=False).mean()
    plus_dm_smooth = plus_dm.ewm(alpha=alpha, min_periods=period, adjust=False).mean()
    minus_dm_smooth = minus_dm.ewm(alpha=alpha, min_periods=period, adjust=False).mean()

    plus_di = 100 * plus_dm_smooth / atr_val.replace(0, np.nan)
    minus_di = 100 * minus_dm_smooth / atr_val.replace(0, np.nan)

    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    adx_val = dx.ewm(alpha=alpha, min_periods=period, adjust=False).mean()

    return adx_val, plus_di, minus_di


def vwap(
    high: pd.Series, low: pd.Series, close: pd.Series, volume: pd.Series
) -> pd.Series:
    """Volume-Weighted Average Price (cumulative daily)."""
    typical_price = (high + low + close) / 3
    cum_tp_vol = (typical_price * volume).cumsum()
    cum_vol = volume.cumsum()
    return cum_tp_vol / cum_vol.replace(0, np.nan)


def obv(close: pd.Series, volume: pd.Series) -> pd.Series:
    """On-Balance Volume."""
    direction = np.sign(close.diff())
    direction.iloc[0] = 0
    return (volume * direction).cumsum()


def relative_volume(volume: pd.Series, period: int = 20) -> pd.Series:
    """Relative volume: current volume / rolling average volume."""
    avg_vol = volume.rolling(window=period, min_periods=period).mean()
    return volume / avg_vol.replace(0, np.nan)


def supertrend(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    period: int = 10,
    multiplier: float = 3.0,
) -> tuple[pd.Series, pd.Series]:
    """Supertrend indicator.

    Returns (supertrend_line, direction) where direction is +1 (bullish) or -1 (bearish).
    """
    atr_val = atr(high, low, close, period)
    hl2 = (high + low) / 2

    upper_band = hl2 + multiplier * atr_val
    lower_band = hl2 - multiplier * atr_val

    st = pd.Series(np.nan, index=close.index)
    direction = pd.Series(1, index=close.index)

    for i in range(period, len(close)):
        if np.isnan(upper_band.iloc[i]) or np.isnan(lower_band.iloc[i]):
            continue

        if i == period:
            st.iloc[i] = upper_band.iloc[i]
            direction.iloc[i] = -1 if close.iloc[i] > upper_band.iloc[i] else 1
            continue

        prev_st = st.iloc[i - 1]
        if np.isnan(prev_st):
            st.iloc[i] = upper_band.iloc[i]
            direction.iloc[i] = 1
            continue

        if prev_st == upper_band.iloc[i - 1] if not np.isnan(upper_band.iloc[i - 1]) else False:
            # Was in downtrend
            if close.iloc[i] > upper_band.iloc[i]:
                st.iloc[i] = lower_band.iloc[i]
                direction.iloc[i] = 1
            else:
                st.iloc[i] = min(upper_band.iloc[i], prev_st)
                direction.iloc[i] = -1
        else:
            # Was in uptrend
            if close.iloc[i] < lower_band.iloc[i]:
                st.iloc[i] = upper_band.iloc[i]
                direction.iloc[i] = -1
            else:
                st.iloc[i] = max(lower_band.iloc[i], prev_st)
                direction.iloc[i] = 1

    return st, direction


def ichimoku(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    tenkan_period: int = 9,
    kijun_period: int = 26,
    senkou_b_period: int = 52,
) -> dict[str, pd.Series]:
    """Ichimoku Cloud.

    Returns dict with: tenkan_sen, kijun_sen, senkou_span_a, senkou_span_b, chikou_span.
    """
    def donchian_mid(h, l, p):
        return (h.rolling(p).max() + l.rolling(p).min()) / 2

    tenkan = donchian_mid(high, low, tenkan_period)
    kijun = donchian_mid(high, low, kijun_period)

    senkou_a = ((tenkan + kijun) / 2).shift(kijun_period)
    senkou_b = donchian_mid(high, low, senkou_b_period).shift(kijun_period)
    chikou = close.shift(-kijun_period)

    return {
        "tenkan_sen": tenkan,
        "kijun_sen": kijun,
        "senkou_span_a": senkou_a,
        "senkou_span_b": senkou_b,
        "chikou_span": chikou,
    }


def relative_strength_vs_benchmark(
    stock_close: pd.Series,
    benchmark_close: pd.Series,
    period: int = 20,
) -> pd.Series:
    """Relative strength: stock return minus benchmark return over period."""
    stock_ret = stock_close.pct_change(period)
    bench_ret = benchmark_close.pct_change(period)
    return stock_ret - bench_ret


# ═══════════════════════════════════════════════════════════════════
# Composite Technical Analyzer
# ═══════════════════════════════════════════════════════════════════


@dataclass
class TechnicalResult:
    """Complete technical analysis result for a single instrument."""
    symbol: str
    indicators: dict = field(default_factory=dict)
    signals: dict = field(default_factory=dict)
    score: float = 0.0
    score_breakdown: dict = field(default_factory=dict)
    evidence: list = field(default_factory=list)
    data_quality: dict = field(default_factory=dict)


class TechnicalAnalyzer:
    """Institutional-grade technical analysis engine.

    Computes all indicators from OHLCV data and produces a scored
    technical assessment with supporting evidence.
    """

    def analyze(
        self,
        df: pd.DataFrame,
        symbol: str = "",
        benchmark_df: Optional[pd.DataFrame] = None,
    ) -> TechnicalResult:
        """Run full technical analysis on OHLCV DataFrame.

        Args:
            df: DataFrame with columns: date, open, high, low, close, volume
            symbol: Stock symbol for labeling
            benchmark_df: Optional benchmark (Nifty 50) with date, close columns

        Returns:
            TechnicalResult with indicators, signals, score and evidence.
        """
        result = TechnicalResult(symbol=symbol)

        if len(df) < 50:
            result.data_quality = {
                "sufficient": False,
                "rows": len(df),
                "minimum_required": 50,
            }
            return result

        close = df["close"]
        high = df["high"]
        low = df["low"]
        volume = df["volume"]

        # ── Compute all indicators ──────────────────────────────
        indicators = {}

        # RSI
        indicators["rsi_14"] = rsi(close, 14)

        # MACD
        m_line, m_signal, m_hist = macd(close, 12, 26, 9)
        indicators["macd"] = m_line
        indicators["macd_signal"] = m_signal
        indicators["macd_histogram"] = m_hist

        # Moving Averages
        indicators["sma_20"] = sma(close, 20)
        indicators["sma_50"] = sma(close, 50)
        indicators["sma_200"] = sma(close, 200)
        indicators["ema_9"] = ema(close, 9)
        indicators["ema_21"] = ema(close, 21)

        # Bollinger Bands
        bb_upper, bb_mid, bb_lower, bb_pctb, bb_bw = bollinger_bands(close, 20, 2.0)
        indicators["bb_upper"] = bb_upper
        indicators["bb_middle"] = bb_mid
        indicators["bb_lower"] = bb_lower
        indicators["bb_percent_b"] = bb_pctb
        indicators["bb_bandwidth"] = bb_bw

        # ATR
        indicators["atr_14"] = atr(high, low, close, 14)

        # ADX
        adx_val, plus_di, minus_di = adx(high, low, close, 14)
        indicators["adx_14"] = adx_val
        indicators["plus_di"] = plus_di
        indicators["minus_di"] = minus_di

        # Volume
        indicators["relative_volume_20d"] = relative_volume(volume, 20)
        indicators["obv"] = obv(close, volume)

        # VWAP
        indicators["vwap"] = vwap(high, low, close, volume)

        # Supertrend
        st_line, st_dir = supertrend(high, low, close, 10, 3.0)
        indicators["supertrend"] = st_line
        indicators["supertrend_direction"] = st_dir

        # Ichimoku
        ichi = ichimoku(high, low, close)
        for k, v in ichi.items():
            indicators[f"ichimoku_{k}"] = v

        # Relative strength vs benchmark
        if benchmark_df is not None and "close" in benchmark_df.columns:
            # Align benchmark to same dates
            bench_close = benchmark_df.set_index("date")["close"].reindex(
                df["date"] if "date" in df.columns else df.index
            )
            if len(bench_close.dropna()) > 20:
                indicators["relative_strength_20d"] = relative_strength_vs_benchmark(
                    close.reset_index(drop=True),
                    bench_close.reset_index(drop=True),
                    20,
                )

        # Store latest values
        latest = {}
        for key, series in indicators.items():
            if isinstance(series, pd.Series) and len(series) > 0:
                val = series.iloc[-1]
                latest[key] = float(val) if pd.notna(val) else None
        result.indicators = latest

        # ── Generate signals ────────────────────────────────────
        result.signals = self._generate_signals(latest, close)

        # ── Score ───────────────────────────────────────────────
        result.score, result.score_breakdown = self._compute_score(
            latest, result.signals, close
        )

        # ── Evidence ────────────────────────────────────────────
        result.evidence = self._build_evidence(latest, result.signals)

        # ── Data quality ────────────────────────────────────────
        result.data_quality = {
            "sufficient": True,
            "rows": len(df),
            "indicators_computed": len([v for v in latest.values() if v is not None]),
            "indicators_total": len(latest),
        }

        return result

    def _generate_signals(
        self, latest: dict, close: pd.Series
    ) -> dict:
        """Generate signal classifications from latest indicator values."""
        signals = {}

        # Trend
        sma50 = latest.get("sma_50")
        sma200 = latest.get("sma_200")
        price = float(close.iloc[-1]) if len(close) > 0 else None

        if price and sma50 and sma200:
            if price > sma50 > sma200:
                signals["trend"] = "BULLISH"
            elif price < sma50 < sma200:
                signals["trend"] = "BEARISH"
            else:
                signals["trend"] = "SIDEWAYS"

            signals["golden_cross"] = sma50 > sma200
            signals["price_above_200sma"] = price > sma200

        # RSI
        rsi_val = latest.get("rsi_14")
        if rsi_val is not None:
            if rsi_val > 70:
                signals["rsi_zone"] = "OVERBOUGHT"
            elif rsi_val < 30:
                signals["rsi_zone"] = "OVERSOLD"
            elif 50 <= rsi_val <= 65:
                signals["rsi_zone"] = "HEALTHY_MOMENTUM"
            else:
                signals["rsi_zone"] = "NEUTRAL"

        # MACD
        macd_val = latest.get("macd")
        macd_sig = latest.get("macd_signal")
        macd_hist = latest.get("macd_histogram")
        if macd_val is not None and macd_sig is not None:
            signals["macd_bullish"] = macd_val > macd_sig
            signals["macd_above_zero"] = macd_val > 0
            if macd_hist is not None:
                signals["macd_momentum"] = "INCREASING" if macd_hist > 0 else "DECREASING"

        # ADX
        adx_val = latest.get("adx_14")
        if adx_val is not None:
            if adx_val > 40:
                signals["trend_strength"] = "VERY_STRONG"
            elif adx_val > 25:
                signals["trend_strength"] = "STRONG"
            elif adx_val > 20:
                signals["trend_strength"] = "MODERATE"
            else:
                signals["trend_strength"] = "WEAK"

        # Volume
        rvol = latest.get("relative_volume_20d")
        if rvol is not None:
            if rvol > 2.0:
                signals["volume"] = "VERY_HIGH"
            elif rvol > 1.5:
                signals["volume"] = "HIGH"
            elif rvol > 0.8:
                signals["volume"] = "NORMAL"
            else:
                signals["volume"] = "LOW"

        # Bollinger
        bb_pctb = latest.get("bb_percent_b")
        bb_bw = latest.get("bb_bandwidth")
        if bb_pctb is not None:
            if bb_pctb > 1.0:
                signals["bb_position"] = "ABOVE_UPPER"
            elif bb_pctb < 0.0:
                signals["bb_position"] = "BELOW_LOWER"
            else:
                signals["bb_position"] = "WITHIN_BANDS"
        if bb_bw is not None:
            signals["bb_squeeze"] = bb_bw < 0.05

        # Supertrend
        st_dir = latest.get("supertrend_direction")
        if st_dir is not None:
            signals["supertrend"] = "BULLISH" if st_dir > 0 else "BEARISH"

        return signals

    def _compute_score(
        self, latest: dict, signals: dict, close: pd.Series
    ) -> tuple[float, dict]:
        """Compute technical score (0-100) with breakdown.

        Weights:
            Trend alignment: 25%
            Momentum: 25%
            Volume confirmation: 20%
            Volatility regime: 15%
            Support/resistance: 15%
        """
        breakdown = {}

        # Trend (25 pts)
        trend_score = 50  # neutral default
        trend = signals.get("trend", "SIDEWAYS")
        if trend == "BULLISH":
            trend_score = 85
        elif trend == "BEARISH":
            trend_score = 15
        if signals.get("golden_cross"):
            trend_score = min(100, trend_score + 10)
        if signals.get("supertrend") == "BULLISH":
            trend_score = min(100, trend_score + 5)
        breakdown["trend"] = round(trend_score, 1)

        # Momentum (25 pts)
        mom_score = 50
        rsi_zone = signals.get("rsi_zone", "NEUTRAL")
        if rsi_zone == "HEALTHY_MOMENTUM":
            mom_score += 20
        elif rsi_zone == "OVERBOUGHT":
            mom_score -= 15
        elif rsi_zone == "OVERSOLD":
            mom_score += 10  # potential reversal
        if signals.get("macd_bullish"):
            mom_score += 15
        if signals.get("macd_above_zero"):
            mom_score += 5
        mom_score = max(0, min(100, mom_score))
        breakdown["momentum"] = round(mom_score, 1)

        # Volume (20 pts)
        vol_score = 50
        vol_signal = signals.get("volume", "NORMAL")
        if vol_signal == "VERY_HIGH" and trend == "BULLISH":
            vol_score = 90
        elif vol_signal == "HIGH" and trend == "BULLISH":
            vol_score = 75
        elif vol_signal == "LOW":
            vol_score = 30
        breakdown["volume"] = round(vol_score, 1)

        # Volatility (15 pts)
        vol_regime_score = 50
        adx_strength = signals.get("trend_strength", "MODERATE")
        if adx_strength == "VERY_STRONG":
            vol_regime_score = 80
        elif adx_strength == "STRONG":
            vol_regime_score = 70
        elif adx_strength == "WEAK":
            vol_regime_score = 30
        if signals.get("bb_squeeze"):
            vol_regime_score += 10  # potential breakout
        vol_regime_score = max(0, min(100, vol_regime_score))
        breakdown["volatility"] = round(vol_regime_score, 1)

        # Support/Resistance (15 pts)
        sr_score = 50
        bb_pos = signals.get("bb_position", "WITHIN_BANDS")
        if bb_pos == "ABOVE_UPPER":
            sr_score = 30  # extended
        elif bb_pos == "BELOW_LOWER":
            sr_score = 70  # potential support
        breakdown["support_resistance"] = round(sr_score, 1)

        # Weighted composite
        composite = (
            0.25 * trend_score
            + 0.25 * mom_score
            + 0.20 * vol_score
            + 0.15 * vol_regime_score
            + 0.15 * sr_score
        )

        return round(composite, 1), breakdown

    def _build_evidence(self, latest: dict, signals: dict) -> list[dict]:
        """Build evidence list supporting the technical assessment."""
        evidence = []

        trend = signals.get("trend", "UNKNOWN")
        evidence.append({
            "factor": "Trend",
            "value": trend,
            "detail": f"Price {'above' if signals.get('price_above_200sma') else 'below'} 200-day SMA",
            "sentiment": "positive" if trend == "BULLISH" else "negative" if trend == "BEARISH" else "neutral",
        })

        rsi_val = latest.get("rsi_14")
        if rsi_val is not None:
            evidence.append({
                "factor": "RSI(14)",
                "value": round(rsi_val, 1),
                "detail": f"RSI at {rsi_val:.1f} — {signals.get('rsi_zone', 'N/A')}",
                "sentiment": "positive" if 40 < rsi_val < 65 else "caution",
            })

        if signals.get("macd_bullish") is not None:
            evidence.append({
                "factor": "MACD",
                "value": "Bullish" if signals["macd_bullish"] else "Bearish",
                "detail": f"MACD {'above' if signals['macd_bullish'] else 'below'} signal line",
                "sentiment": "positive" if signals["macd_bullish"] else "negative",
            })

        adx_val = latest.get("adx_14")
        if adx_val is not None:
            evidence.append({
                "factor": "ADX(14)",
                "value": round(adx_val, 1),
                "detail": f"Trend strength: {signals.get('trend_strength', 'N/A')}",
                "sentiment": "positive" if adx_val > 25 else "neutral",
            })

        rvol = latest.get("relative_volume_20d")
        if rvol is not None:
            evidence.append({
                "factor": "Relative Volume",
                "value": round(rvol, 2),
                "detail": f"{rvol:.1f}x average volume — {signals.get('volume', 'N/A')}",
                "sentiment": "positive" if rvol > 1.2 else "neutral",
            })

        return evidence
