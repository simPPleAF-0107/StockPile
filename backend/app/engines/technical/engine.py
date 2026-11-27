"""
StockPile — Technical Analysis Engine

Institutional-grade technical indicator computation engine.
All calculations use NumPy/Pandas vectorized operations for performance.
Indicators follow standard financial definitions (Wilder's smoothing for RSI/ATR/ADX,
standard EMA for MACD, clamped final bands for Supertrend).

No look-ahead bias: causal analysis uses only past and current bars.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from backend.app.engines.technical.scorer import TechnicalScorer

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════
# Indicator Computation Functions
# ═══════════════════════════════════════════════════════════════════


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Relative Strength Index using Wilder's smoothing (EWM alpha=1/period).

    Returns NaN during warmup; 50.0 when both avg gain and loss are 0 (flat series);
    100.0 when avg loss is 0 and avg gain > 0.
    """
    if period <= 0:
        raise ValueError("period must be positive")
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)

    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()

    out = pd.Series(np.nan, index=close.index, dtype=float)
    valid = avg_gain.notna() & avg_loss.notna()
    flat = valid & (avg_gain == 0.0) & (avg_loss == 0.0)
    pure_up = valid & (avg_loss == 0.0) & (avg_gain > 0.0)
    normal = valid & (avg_loss > 0.0)

    out[flat] = 50.0
    out[pure_up] = 100.0
    rs = avg_gain[normal] / avg_loss[normal]
    out[normal] = 100.0 - (100.0 / (1.0 + rs))
    return out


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

    band_width = upper - lower
    percent_b = (close - lower) / band_width.replace(0, np.nan)
    bandwidth = band_width / middle.replace(0, np.nan)

    return upper, middle, lower, percent_b, bandwidth


def atr(
    high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14
) -> pd.Series:
    """Average True Range (Wilder's smoothing)."""
    if period <= 0:
        raise ValueError("period must be positive")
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
    if period <= 0:
        raise ValueError("period must be positive")
    prev_high = high.shift(1)
    prev_low = low.shift(1)
    prev_close = close.shift(1)

    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

    plus_dm = high - prev_high
    minus_dm = prev_low - low

    plus_dm = plus_dm.where((plus_dm > minus_dm) & (plus_dm > 0), 0.0)
    minus_dm = minus_dm.where((minus_dm > plus_dm) & (minus_dm > 0), 0.0)

    alpha = 1 / period
    atr_val = tr.ewm(alpha=alpha, min_periods=period, adjust=False).mean()
    plus_dm_smooth = plus_dm.ewm(alpha=alpha, min_periods=period, adjust=False).mean()
    minus_dm_smooth = minus_dm.ewm(alpha=alpha, min_periods=period, adjust=False).mean()

    plus_di = 100 * plus_dm_smooth / atr_val.replace(0, np.nan)
    minus_di = 100 * minus_dm_smooth / atr_val.replace(0, np.nan)

    di_sum = plus_di + minus_di
    dx = 100 * (plus_di - minus_di).abs() / di_sum.replace(0, np.nan)
    zero_di = (di_sum == 0) & atr_val.notna() & (atr_val > 0)
    dx = dx.where(~zero_di, 0.0)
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
    if len(direction) > 0:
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
    """Supertrend indicator using clamped final bands and explicit state transitions.

    Returns (supertrend_line, direction) where direction is +1.0 (bullish),
    -1.0 (bearish), or NaN during the ATR warmup period.
    """
    if period <= 0:
        raise ValueError("period must be positive")
    atr_val = atr(high, low, close, period)
    hl2 = (high + low) / 2.0

    basic_upper = hl2 + multiplier * atr_val
    basic_lower = hl2 - multiplier * atr_val

    n = len(close)
    st = pd.Series(np.nan, index=close.index, dtype=float)
    direction = pd.Series(np.nan, index=close.index, dtype=float)

    final_upper = np.full(n, np.nan, dtype=float)
    final_lower = np.full(n, np.nan, dtype=float)

    for i in range(n):
        bu = basic_upper.iloc[i]
        bl = basic_lower.iloc[i]
        c = close.iloc[i]
        if pd.isna(bu) or pd.isna(bl) or pd.isna(c):
            continue

        bu_f = float(bu)
        bl_f = float(bl)
        c_f = float(c)

        has_prev = i > 0 and pd.notna(direction.iloc[i - 1]) and pd.notna(close.iloc[i - 1])
        if not has_prev:
            final_upper[i] = bu_f
            final_lower[i] = bl_f
            if c_f > bu_f:
                direction.iloc[i] = 1.0
                st.iloc[i] = final_lower[i]
            else:
                direction.iloc[i] = -1.0
                st.iloc[i] = final_upper[i]
            continue

        prev_c = float(close.iloc[i - 1])
        prev_fu = final_upper[i - 1]
        prev_fl = final_lower[i - 1]
        prev_dir = float(direction.iloc[i - 1])

        final_upper[i] = bu_f if (bu_f < prev_fu or prev_c > prev_fu) else prev_fu
        final_lower[i] = bl_f if (bl_f > prev_fl or prev_c < prev_fl) else prev_fl

        if prev_dir < 0:
            if c_f > final_upper[i]:
                direction.iloc[i] = 1.0
                st.iloc[i] = final_lower[i]
            else:
                direction.iloc[i] = -1.0
                st.iloc[i] = final_upper[i]
        else:
            if c_f < final_lower[i]:
                direction.iloc[i] = -1.0
                st.iloc[i] = final_upper[i]
            else:
                direction.iloc[i] = 1.0
                st.iloc[i] = final_lower[i]

    return st, direction


def ichimoku(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    tenkan_period: int = 9,
    kijun_period: int = 26,
    senkou_b_period: int = 52,
    causal: bool = True,
) -> dict[str, pd.Series]:
    """Ichimoku Cloud.

    In `causal=True` (default), omits future-shifted `chikou_span` and provides
    causal `chikou_bullish` (close > close.shift(kijun_period)) with zero look-ahead.
    Set `causal=False` only for historical chart overlays (`chikou_span`).
    """
    def donchian_mid(h: pd.Series, l_: pd.Series, p: int) -> pd.Series:
        return (h.rolling(p).max() + l_.rolling(p).min()) / 2

    tenkan = donchian_mid(high, low, tenkan_period)
    kijun = donchian_mid(high, low, kijun_period)

    senkou_a = ((tenkan + kijun) / 2).shift(kijun_period)
    senkou_b = donchian_mid(high, low, senkou_b_period).shift(kijun_period)

    out: dict[str, pd.Series] = {
        "tenkan_sen": tenkan,
        "kijun_sen": kijun,
        "senkou_span_a": senkou_a,
        "senkou_span_b": senkou_b,
    }
    if causal:
        lagged_close = close.shift(kijun_period)
        chikou_bullish = pd.Series(np.nan, index=close.index, dtype=float)
        valid = close.notna() & lagged_close.notna()
        chikou_bullish.loc[valid] = (close.loc[valid] > lagged_close.loc[valid]).astype(float)
        out["chikou_bullish"] = chikou_bullish
    else:
        out["chikou_span"] = close.shift(-kijun_period)

    return out


def relative_strength_vs_benchmark(
    stock_close: pd.Series,
    benchmark_close: pd.Series,
    period: int = 20,
) -> pd.Series:
    """Relative strength: stock return minus benchmark return on aligned index."""
    s_aligned, b_aligned = stock_close.align(benchmark_close, join="inner")
    stock_ret = s_aligned.pct_change(period, fill_method=None)
    bench_ret = b_aligned.pct_change(period, fill_method=None)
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
    warnings: list[str] = field(default_factory=list)
    data_coverage: float = 0.0
    insufficient_evidence: bool = False
    missing_fields: list[str] = field(default_factory=list)
    data_timestamp: str | None = None
    methodology_version: str = "technical-v1.0"


class TechnicalAnalyzer:
    """Institutional-grade technical analysis engine.

    Computes all indicators from OHLCV data and produces a scored
    technical assessment with supporting evidence.
    """

    def analyze(
        self,
        df: pd.DataFrame,
        symbol: str = "",
        benchmark_df: pd.DataFrame | None = None,
    ) -> TechnicalResult:
        """Run full technical analysis on OHLCV DataFrame."""
        result = TechnicalResult(symbol=symbol)

        if df is None or len(df) < 50:
            rows = 0 if df is None else len(df)
            result.insufficient_evidence = True
            result.data_coverage = 0.0
            result.data_quality = {
                "sufficient": False,
                "rows": rows,
                "minimum_required": 50,
            }
            result.warnings.append(f"Insufficient price history: need >= 50 sessions, got {rows}")
            return result

        work_df = df.copy()
        if "date" in work_df.columns:
            work_df["_norm_date"] = pd.to_datetime(work_df["date"]).dt.normalize()
            if not work_df["_norm_date"].is_monotonic_increasing:
                work_df = work_df.sort_values("_norm_date", kind="mergesort")
                result.warnings.append("Input OHLCV sorted ascending by date for causal computation")
            work_df = work_df.drop_duplicates(subset=["_norm_date"], keep="last").reset_index(drop=True)
            result.data_timestamp = str(work_df["date"].iloc[-1])

        if len(work_df) < 50:
            result.insufficient_evidence = True
            result.data_coverage = 0.0
            result.data_quality = {
                "sufficient": False,
                "rows": len(work_df),
                "minimum_required": 50,
            }
            result.warnings.append("Insufficient unique sessions after deduplication (< 50)")
            return result

        close = work_df["close"].astype(float)
        high = work_df["high"].astype(float)
        low = work_df["low"].astype(float)
        volume = work_df["volume"].astype(float)

        indicators: dict[str, pd.Series] = {}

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

        # 52-week high/low proximity
        high_252 = high.rolling(252, min_periods=252).max()
        low_252 = low.rolling(252, min_periods=252).min()
        indicators["pct_from_52w_high"] = (close - high_252) / high_252.replace(0, np.nan)
        indicators["pct_from_52w_low"] = (close - low_252) / low_252.replace(0, np.nan)

        # ATR & ADX
        indicators["atr_14"] = atr(high, low, close, 14)
        adx_val, plus_di, minus_di = adx(high, low, close, 14)
        indicators["adx_14"] = adx_val
        indicators["plus_di"] = plus_di
        indicators["minus_di"] = minus_di

        # Volume & VWAP
        indicators["relative_volume_20d"] = relative_volume(volume, 20)
        indicators["obv"] = obv(close, volume)
        indicators["vwap"] = vwap(high, low, close, volume)

        # Supertrend
        st_line, st_dir = supertrend(high, low, close, 10, 3.0)
        indicators["supertrend"] = st_line
        indicators["supertrend_direction"] = st_dir

        # Causal Ichimoku
        ichi = ichimoku(high, low, close, causal=True)
        for k, v in ichi.items():
            indicators[f"ichimoku_{k}"] = v

        # Date-aligned Relative Strength vs Benchmark
        if benchmark_df is not None and "close" in benchmark_df.columns and "_norm_date" in work_df.columns:
            if "date" in benchmark_df.columns:
                bdf = benchmark_df.copy()
                bdf["_norm_date"] = pd.to_datetime(bdf["date"]).dt.normalize()
                bdf = bdf.sort_values("_norm_date", kind="mergesort").drop_duplicates(
                    subset=["_norm_date"], keep="last"
                )
                bench_series = bdf.set_index("_norm_date")["close"].astype(float)
            else:
                bench_series = benchmark_df["close"].astype(float)

            stock_dated = pd.Series(close.values, index=work_df["_norm_date"])
            rs_aligned = relative_strength_vs_benchmark(stock_dated, bench_series, 20)
            if len(rs_aligned.dropna()) > 0:
                indicators["relative_strength_20d"] = pd.Series(
                    rs_aligned.reindex(work_df["_norm_date"]).values, index=work_df.index
                )

        # Latest indicator snapshot
        latest: dict[str, float | None] = {}
        missing_fields: list[str] = []
        for key, series in indicators.items():
            if isinstance(series, pd.Series) and len(series) > 0:
                val = series.iloc[-1]
                if pd.notna(val) and np.isfinite(val):
                    latest[key] = float(val)
                else:
                    latest[key] = None
                    missing_fields.append(key)

        result.indicators = latest
        result.missing_fields = missing_fields

        if len(work_df) < 200:
            result.warnings.append(
                f"History has {len(work_df)} sessions (< 200): 200-day SMA and 52-week levels unavailable"
            )
        if (volume <= 0).all() or volume.iloc[-1] <= 0:
            result.warnings.append(
                "Zero or non-positive volume detected; volume confirmation unavailable"
            )

        # Signals, score, and evidence
        result.signals = self._generate_signals(latest, close)
        result.score, result.score_breakdown = self._compute_score(
            latest, result.signals, close
        )
        result.evidence = self._build_evidence(latest, result.signals)

        computed = len([v for v in latest.values() if v is not None])
        total_ind = len(latest)
        coverage = computed / total_ind if total_ind > 0 else 0.0
        result.data_coverage = round(coverage, 4)
        result.insufficient_evidence = False
        result.data_quality = {
            "sufficient": True,
            "rows": len(work_df),
            "indicators_computed": computed,
            "indicators_total": total_ind,
            "coverage_pct": round(100.0 * coverage, 1),
        }

        return result

    def _generate_signals(
        self, latest: dict, close: pd.Series
    ) -> dict:
        """Generate signal classifications from latest indicator values."""
        signals: dict = {}

        sma20 = latest.get("sma_20")
        sma50 = latest.get("sma_50")
        sma200 = latest.get("sma_200")
        price = float(close.iloc[-1]) if len(close) > 0 else None

        if price is not None and sma50 is not None and sma200 is not None:
            if price > sma50 > sma200:
                signals["trend"] = "BULLISH"
            elif price < sma50 < sma200:
                signals["trend"] = "BEARISH"
            else:
                signals["trend"] = "SIDEWAYS"
            signals["trend_basis"] = "SMA_50_200"
            signals["golden_cross"] = sma50 > sma200
            signals["price_above_200sma"] = price > sma200
        elif price is not None and sma50 is not None and sma20 is not None:
            if price > sma20 > sma50:
                signals["trend"] = "BULLISH"
            elif price < sma20 < sma50:
                signals["trend"] = "BEARISH"
            else:
                signals["trend"] = "SIDEWAYS"
            signals["trend_basis"] = "SMA_20_50_SHORT_HISTORY"
            signals["price_above_200sma"] = None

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
        """Compute technical score (0-100) using TechnicalScorer rules."""
        row_data: dict[str, float] = {
            k: v for k, v in latest.items() if v is not None
        }
        if len(close) > 0 and pd.notna(close.iloc[-1]):
            row_data["close"] = float(close.iloc[-1])
        if len(close) > 1 and pd.notna(close.iloc[-2]):
            row_data["prev_close"] = float(close.iloc[-2])

        scorer = TechnicalScorer()
        row = pd.Series(row_data)

        trend_score, _ = scorer._score_trend(row)
        mom_score, _ = scorer._score_momentum(row)
        vol_score, _ = scorer._score_volume(row)
        vol_regime_score, _ = scorer._score_volatility(row)
        sr_score, _ = scorer._score_position(row)

        breakdown = {
            "trend": round(trend_score, 1),
            "momentum": round(mom_score, 1),
            "volume": round(vol_score, 1),
            "volatility": round(vol_regime_score, 1),
            "support_resistance": round(sr_score, 1),
        }

        composite = (
            0.25 * trend_score
            + 0.25 * mom_score
            + 0.20 * vol_score
            + 0.15 * vol_regime_score
            + 0.15 * sr_score
        )
        return round(float(composite), 1), breakdown

    def _build_evidence(self, latest: dict, signals: dict) -> list[dict]:
        """Build evidence list supporting the technical assessment."""
        evidence = []

        trend = signals.get("trend", "UNKNOWN")
        above_200 = signals.get("price_above_200sma")
        if above_200 is not None:
            trend_detail = f"Price {'above' if above_200 else 'below'} 200-day SMA"
        elif signals.get("trend_basis") == "SMA_20_50_SHORT_HISTORY":
            trend_detail = "200-day SMA unavailable (< 200 sessions); using 20/50-day SMA trend"
        else:
            trend_detail = "Trend moving averages incomplete"

        evidence.append({
            "factor": "Trend",
            "value": trend,
            "detail": trend_detail,
            "sentiment": (
                "positive"
                if trend == "BULLISH"
                else "negative"
                if trend == "BEARISH"
                else "neutral"
            ),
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
                "sentiment": "positive" if rvol > 1.2 and trend == "BULLISH" else "neutral",
            })

        return evidence
