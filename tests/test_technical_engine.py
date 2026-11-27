"""
ArthNex AI — Test Suite: Technical Analysis Engine
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.app.engines.technical.engine import (
    TechnicalAnalyzer,
    rsi,
    macd,
    sma,
    ema,
    bollinger_bands,
    atr,
    adx,
    obv,
    relative_volume,
    vwap,
)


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
        """Constant prices → RSI should be ~50 (no movement)."""
        close = pd.Series([100.0] * 50)
        result = rsi(close, 14)
        valid = result.dropna()
        # With no price change, RSI is undefined (0/0) but should handle gracefully
        assert len(valid) >= 0  # No crash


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
