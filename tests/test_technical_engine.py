"""
ArthNex AI — Test Suite: Technical Analysis Engine
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.app.engines.technical.engine import (
    TechnicalAnalyzer,
    adx,
    atr,
    bollinger_bands,
    ema,
    ichimoku,
    macd,
    obv,
    relative_strength_vs_benchmark,
    relative_volume,
    rsi,
    sma,
    supertrend,
    vwap,
)
from backend.app.engines.technical.scorer import TechnicalScorer

# ── Fixtures ──────────────────────────────────────────────────────

def _make_ohlcv(n: int = 200, seed: int = 42) -> pd.DataFrame:
    """Generate synthetic OHLCV data for testing."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2023-01-01", periods=n, freq="B")

    close = 100 + np.cumsum(rng.normal(0.05, 1.5, n))
    close = np.maximum(close, 10)  # floor price

    high = close + rng.uniform(0.5, 3, n)
    low = close - rng.uniform(0.5, 3, n)
    low = np.maximum(low, 1)
    open_ = low + rng.uniform(0, 1, n) * (high - low)
    volume = rng.integers(100_000, 5_000_000, n)

    return pd.DataFrame({
        "date": dates,
        "open": open_.round(2),
        "high": high.round(2),
        "low": low.round(2),
        "close": close.round(2),
        "volume": volume,
    })


@pytest.fixture
def ohlcv_df():
    return _make_ohlcv(200)


@pytest.fixture
def short_df():
    return _make_ohlcv(30)


# ── Individual Indicator Tests ────────────────────────────────────

class TestRSI:
    def test_rsi_range(self, ohlcv_df):
        result = rsi(ohlcv_df["close"], 14)
        valid = result.dropna()
        assert len(valid) > 0
        assert valid.min() >= 0
        assert valid.max() <= 100

    def test_rsi_period_14_has_nan_prefix(self, ohlcv_df):
        result = rsi(ohlcv_df["close"], 14)
        # First 13 values should be NaN (need 14 periods)
        assert result.iloc[:13].isna().all()

    def test_rsi_constant_price(self):
        """Constant prices -> RSI should be 50.0 after warmup; pure gains -> 100.0."""
        close = pd.Series([100.0] * 30)
        result = rsi(close, 14)
        assert result.iloc[:14].isna().all()
        assert np.allclose(result.iloc[14:].values, 50.0)

        rising = pd.Series(np.arange(100.0, 130.0))
        res_up = rsi(rising, 14)
        assert np.allclose(res_up.iloc[14:].values, 100.0)

        falling = pd.Series(np.arange(130.0, 100.0, -1.0))
        res_down = rsi(falling, 14)
        assert np.allclose(res_down.iloc[14:].values, 0.0)


class TestMACD:
    def test_macd_returns_three_series(self, ohlcv_df):
        m_line, m_signal, m_hist = macd(ohlcv_df["close"])
        assert len(m_line) == len(ohlcv_df)
        assert len(m_signal) == len(ohlcv_df)
        assert len(m_hist) == len(ohlcv_df)

    def test_macd_histogram_is_difference(self, ohlcv_df):
        m_line, m_signal, m_hist = macd(ohlcv_df["close"])
        valid_idx = m_hist.dropna().index
        np.testing.assert_allclose(
            m_hist.loc[valid_idx].values,
            (m_line - m_signal).loc[valid_idx].values,
            atol=1e-10,
        )


class TestMovingAverages:
    def test_sma_values(self):
        close = pd.Series([1, 2, 3, 4, 5], dtype=float)
        result = sma(close, 3)
        assert result.iloc[2] == pytest.approx(2.0)
        assert result.iloc[4] == pytest.approx(4.0)

    def test_sma_nan_prefix(self, ohlcv_df):
        result = sma(ohlcv_df["close"], 50)
        assert result.iloc[:49].isna().all()
        assert result.iloc[49:].notna().all()

    def test_ema_length(self, ohlcv_df):
        result = ema(ohlcv_df["close"], 21)
        assert len(result) == len(ohlcv_df)


class TestBollingerBands:
    def test_bands_relationship(self, ohlcv_df):
        upper, middle, lower, pctb, bw = bollinger_bands(ohlcv_df["close"], 20, 2.0)
        valid = middle.dropna().index
        assert (upper.loc[valid] >= middle.loc[valid]).all()
        assert (middle.loc[valid] >= lower.loc[valid]).all()

    def test_bandwidth_positive(self, ohlcv_df):
        _, _, _, _, bw = bollinger_bands(ohlcv_df["close"], 20, 2.0)
        valid = bw.dropna()
        assert (valid >= 0).all()


class TestATR:
    def test_atr_positive(self, ohlcv_df):
        result = atr(ohlcv_df["high"], ohlcv_df["low"], ohlcv_df["close"], 14)
        valid = result.dropna()
        assert (valid > 0).all()


class TestADX:
    def test_adx_range(self, ohlcv_df):
        adx_val, plus_di, minus_di = adx(
            ohlcv_df["high"], ohlcv_df["low"], ohlcv_df["close"], 14
        )
        valid = adx_val.dropna()
        assert valid.min() >= 0
        assert valid.max() <= 100


class TestVolume:
    def test_obv_length(self, ohlcv_df):
        result = obv(ohlcv_df["close"], ohlcv_df["volume"])
        assert len(result) == len(ohlcv_df)

    def test_relative_volume_around_one(self, ohlcv_df):
        result = relative_volume(ohlcv_df["volume"], 20)
        valid = result.dropna()
        # Average relative volume should be near 1.0
        assert 0.5 < valid.mean() < 2.0


class TestVWAP:
    def test_vwap_in_price_range(self, ohlcv_df):
        result = vwap(
            ohlcv_df["high"], ohlcv_df["low"], ohlcv_df["close"], ohlcv_df["volume"]
        )
        valid = result.dropna()
        # VWAP should be somewhere in the price range
        assert valid.iloc[-1] > 0


# ── Composite Analyzer Tests ─────────────────────────────────────

class TestTechnicalAnalyzer:
    def test_analyze_returns_result(self, ohlcv_df):
        analyzer = TechnicalAnalyzer()
        result = analyzer.analyze(ohlcv_df, symbol="TEST")
        assert result.symbol == "TEST"
        assert result.data_quality["sufficient"] is True
        assert 0 <= result.score <= 100

    def test_analyze_insufficient_data(self, short_df):
        analyzer = TechnicalAnalyzer()
        result = analyzer.analyze(short_df, symbol="SHORT")
        assert result.data_quality["sufficient"] is False

    def test_analyze_has_indicators(self, ohlcv_df):
        analyzer = TechnicalAnalyzer()
        result = analyzer.analyze(ohlcv_df, symbol="TEST")
        assert "rsi_14" in result.indicators
        assert "sma_50" in result.indicators
        assert "macd" in result.indicators
        assert "atr_14" in result.indicators

    def test_analyze_has_signals(self, ohlcv_df):
        analyzer = TechnicalAnalyzer()
        result = analyzer.analyze(ohlcv_df, symbol="TEST")
        assert "trend" in result.signals or "rsi_zone" in result.signals

    def test_analyze_has_evidence(self, ohlcv_df):
        analyzer = TechnicalAnalyzer()
        result = analyzer.analyze(ohlcv_df, symbol="TEST")
        assert len(result.evidence) > 0
        assert "factor" in result.evidence[0]

    def test_score_breakdown_sums_to_composite(self, ohlcv_df):
        analyzer = TechnicalAnalyzer()
        result = analyzer.analyze(ohlcv_df, symbol="TEST")
        b = result.score_breakdown
        expected = (
            0.25 * b.get("trend", 50)
            + 0.25 * b.get("momentum", 50)
            + 0.20 * b.get("volume", 50)
            + 0.15 * b.get("volatility", 50)
            + 0.15 * b.get("support_resistance", 50)
        )
        assert abs(result.score - expected) < 0.2  # rounding tolerance


class TestSupertrend:
    def test_supertrend_known_7_bar_clamping_and_flip(self):
        h = pd.Series([11, 12, 13, 14, 12.5, 11.5, 13], dtype=float)
        lo = pd.Series([9, 10, 11, 12, 10.5, 9.5, 11], dtype=float)
        c = pd.Series([10, 11, 15, 13, 11.5, 10, 12], dtype=float)
        st, direction = supertrend(h, lo, c, period=3, multiplier=1.0)

        assert st.iloc[:2].isna().all()
        assert direction.iloc[:2].isna().all()
        assert direction.iloc[2] == 1
        assert st.iloc[2] == pytest.approx(10.0, abs=1e-4)
        assert direction.iloc[3] == 1
        assert st.iloc[3] == pytest.approx(10.6667, abs=1e-3)
        # Bar 4: lower band drops to 9.1111, must clamp to previous 10.6667
        assert direction.iloc[4] == 1
        assert st.iloc[4] == pytest.approx(10.6667, abs=1e-3)
        # Bar 5: close=10 < 10.6667 flips to bearish (-1) at FU=12.7593
        assert direction.iloc[5] == -1
        assert st.iloc[5] == pytest.approx(12.7593, abs=1e-3)
        # Bar 6: upper band rises to 14.5062, must clamp to 12.7593 and remain -1
        assert direction.iloc[6] == -1
        assert st.iloc[6] == pytest.approx(12.7593, abs=1e-3)

    def test_supertrend_rising_falling_short(self):
        n = 30
        c_up = pd.Series(np.linspace(100.0, 160.0, n))
        # Linear rise crosses clamped upper band cleanly into sustained +1 uptrend
        _, dir_up = supertrend(c_up + 1.0, c_up - 1.0, c_up, period=10, multiplier=3.0)
        assert dir_up.iloc[-1] == 1
        assert (dir_up.iloc[13:] == 1).all()

        # With narrower multiplier (0.5), settles immediately to +1 on bar 10 onward
        _, dir_up_tight = supertrend(c_up + 1.0, c_up - 1.0, c_up, period=10, multiplier=0.5)
        assert (dir_up_tight.iloc[10:] == 1).all()

        c_dn = pd.Series(np.linspace(160.0, 100.0, n))
        _, dir_dn = supertrend(c_dn + 1.0, c_dn - 1.0, c_dn, period=10, multiplier=3.0)
        assert (dir_dn.dropna() == -1).all()

        st_short, dir_short = supertrend(c_up[:5] + 1, c_up[:5] - 1, c_up[:5], period=10)
        assert st_short.isna().all()
        assert dir_short.isna().all()


class TestCausalAndShortHistory:
    def test_ichimoku_causal_no_future_leakage(self, ohlcv_df):
        prefix = ohlcv_df.iloc[:120].copy()
        shocked = ohlcv_df.copy()
        shocked.loc[120:, "close"] *= 5.0
        shocked.loc[120:, "high"] *= 5.0
        shocked.loc[120:, "low"] *= 5.0

        ich_pre = ichimoku(prefix["high"], prefix["low"], prefix["close"], causal=True)
        ich_full = ichimoku(shocked["high"], shocked["low"], shocked["close"], causal=True)
        assert "chikou_span" not in ich_pre
        assert "chikou_bullish" in ich_pre
        for key in ich_pre:
            pd.testing.assert_series_equal(ich_pre[key], ich_full[key].iloc[:120])

    def test_relative_strength_date_aligned_with_gaps(self, ohlcv_df):
        bench = ohlcv_df[["date", "close"]].copy()
        # Reverse order and drop a middle bar in stock_df
        stock = ohlcv_df.iloc[::-1].drop(index=100).copy()
        res = TechnicalAnalyzer().analyze(stock, symbol="GAPPED", benchmark_df=bench)
        assert res.indicators.get("relative_strength_20d") is not None
        assert res.indicators["relative_strength_20d"] == pytest.approx(0.0, abs=0.05)

        rs_direct = relative_strength_vs_benchmark(
            stock.set_index("date")["close"].sort_index(),
            bench.set_index("date")["close"].sort_index(),
            period=20,
        )
        assert rs_direct.dropna().iloc[-1] == pytest.approx(0.0, abs=1e-9)

    def test_short_history_80_bars_no_false_200sma_claim(self):
        short80 = _make_ohlcv(80)
        res = TechnicalAnalyzer().analyze(short80, symbol="SHORT80")
        assert res.signals.get("price_above_200sma") is None
        assert res.signals.get("trend_basis") == "SMA_20_50_SHORT_HISTORY"
        assert not any("below 200-day SMA" in ev.get("detail", "") for ev in res.evidence)
        assert any("200" in w for w in res.warnings)

    def test_zero_volume_edge_case(self, ohlcv_df):
        zero_vol = ohlcv_df.copy()
        zero_vol["volume"] = 0
        res = TechnicalAnalyzer().analyze(zero_vol, symbol="ZEROVOL")
        assert res.score_breakdown["volume"] != 90.0
        assert any("volume" in w.lower() for w in res.warnings)

    def test_technical_scorer_canonical_keys_and_directional_volume(self, ohlcv_df):
        df = ohlcv_df.copy()
        df["sma_20"] = sma(df["close"], 20)
        df["sma_50"] = sma(df["close"], 50)
        df["sma_200"] = sma(df["close"], 200)
        df["rsi_14"] = 32.0  # Previously dead-zoned 30..35
        df["macd_histogram"] = -1.0
        df["adx_14"] = 30.0
        df["plus_di"] = 10.0
        df["minus_di"] = 25.0
        df["supertrend_direction"] = -1
        df["relative_volume_20d"] = 2.5
        _, _, _, pctb, bw = bollinger_bands(df["close"], 20, 2.0)
        df["bb_percent_b"] = pctb
        df["bb_bandwidth"] = bw

        scorer = TechnicalScorer()
        scored = scorer.score(df)
        assert isinstance(scored["score"], float)
        assert 0.0 <= scored["score"] <= 100.0
        # High volume on a bearish setup must not boost volume confirmation to 80
        assert scored["breakdown"]["volume"]["score"] <= 50.0
        assert any("RSI" in e for e in scored["evidence"])
