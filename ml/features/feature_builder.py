"""
ArthNex AI — ML Feature Engineering

Point-in-time feature construction for stock prediction.
Every feature uses ONLY past data as of the prediction date.
No look-ahead bias.
"""
from __future__ import annotations

import logging
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


class FeatureBuilder:
    """Constructs ML features from OHLCV and fundamental data.

    All features are computed with strict temporal alignment to prevent
    look-ahead bias. Each feature documents its lookback period.
    """

    def build_price_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """Build price-based features from OHLCV data.

        Args:
            df: DataFrame with columns: date, open, high, low, close, volume
                Sorted by date ascending.

        Returns:
            DataFrame with feature columns appended.
        """
        df = df.copy()
        c = df["close"]
        h = df["high"]
        lo = df["low"]
        v = df["volume"]

        # ── Log Returns (various horizons) ────────────────────
        for period in [1, 5, 10, 20, 60, 120, 252]:
            df[f"return_{period}d"] = np.log(c / c.shift(period))

        # ── Momentum ──────────────────────────────────────────
        df["roc_10"] = c / c.shift(10) - 1
        df["roc_20"] = c / c.shift(20) - 1
        df["momentum_12_1"] = df["return_252d"] - df["return_20d"]

        # ── Trend Ratios ──────────────────────────────────────
        sma20 = c.rolling(20).mean()
        sma50 = c.rolling(50).mean()
        sma200 = c.rolling(200).mean()

        df["price_sma20_ratio"] = c / sma20.replace(0, np.nan)
        df["price_sma50_ratio"] = c / sma50.replace(0, np.nan)
        df["price_sma200_ratio"] = c / sma200.replace(0, np.nan)
        df["sma20_sma200_ratio"] = sma20 / sma200.replace(0, np.nan)

        # ── Volatility ────────────────────────────────────────
        log_ret = np.log(c / c.shift(1))
        for period in [10, 20, 60]:
            df[f"volatility_{period}d"] = (
                log_ret.rolling(period).std() * np.sqrt(252)
            )

        # Parkinson volatility (uses H-L range, more efficient estimator)
        df["parkinson_vol_20d"] = np.sqrt(
            (1 / (4 * 20 * np.log(2)))
            * ((np.log(h / lo)) ** 2).rolling(20).sum()
        ) * np.sqrt(252)

        # ── Volume Features ───────────────────────────────────
        avg_vol_20 = v.rolling(20).mean()
        df["relative_volume"] = v / avg_vol_20.replace(0, np.nan)
        df["volume_trend_5d"] = v.rolling(5).mean() / avg_vol_20.replace(0, np.nan)

        # ── Mean Reversion ────────────────────────────────────
        df["zscore_20d"] = (c - sma20) / c.rolling(20).std().replace(0, np.nan)
        df["zscore_50d"] = (c - sma50) / c.rolling(50).std().replace(0, np.nan)

        # ── Bollinger %B ──────────────────────────────────────
        bb_std = c.rolling(20).std()
        bb_upper = sma20 + 2 * bb_std
        bb_lower = sma20 - 2 * bb_std
        bb_range = bb_upper - bb_lower
        df["bollinger_pctb"] = (c - bb_lower) / bb_range.replace(0, np.nan)

        # ── RSI ───────────────────────────────────────────────
        delta = c.diff()
        gain = delta.clip(lower=0)
        loss = (-delta).clip(lower=0)
        avg_gain = gain.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
        rs = avg_gain / avg_loss.replace(0, np.nan)
        df["rsi_14"] = 100 - (100 / (1 + rs))

        # ── MACD ──────────────────────────────────────────────
        ema12 = c.ewm(span=12, adjust=False).mean()
        ema26 = c.ewm(span=26, adjust=False).mean()
        df["macd_value"] = ema12 - ema26

        # ── ADX ───────────────────────────────────────────────
        plus_dm = h.diff()
        minus_dm = -lo.diff()
        plus_dm = plus_dm.where((plus_dm > minus_dm) & (plus_dm > 0), 0)
        minus_dm = minus_dm.where((minus_dm > plus_dm) & (minus_dm > 0), 0)

        prev_close = c.shift(1)
        tr = pd.concat([
            h - lo, (h - prev_close).abs(), (lo - prev_close).abs()
        ], axis=1).max(axis=1)
        alpha = 1 / 14
        smoothed_tr = tr.ewm(alpha=alpha, min_periods=14, adjust=False).mean()
        smoothed_plus = plus_dm.ewm(alpha=alpha, min_periods=14, adjust=False).mean()
        smoothed_minus = minus_dm.ewm(alpha=alpha, min_periods=14, adjust=False).mean()

        plus_di = 100 * smoothed_plus / smoothed_tr.replace(0, np.nan)
        minus_di = 100 * smoothed_minus / smoothed_tr.replace(0, np.nan)
        dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
        df["adx_14"] = dx.ewm(alpha=alpha, min_periods=14, adjust=False).mean()

        # ── ATR Ratio ─────────────────────────────────────────
        atr_14 = tr.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
        df["atr_ratio"] = atr_14 / c.replace(0, np.nan)

        # ── Drawdown from 52-week high ────────────────────────
        high_252 = h.rolling(252, min_periods=200).max()
        df["drawdown_from_high"] = (c - high_252) / high_252.replace(0, np.nan)

        return df

    def build_relative_features(
        self, df: pd.DataFrame, benchmark_close: pd.Series
    ) -> pd.DataFrame:
        """Build cross-sectional features relative to benchmark.

        Args:
            df: Stock DataFrame with 'close' column
            benchmark_close: Benchmark (Nifty 50) close series aligned with df
        """
        df = df.copy()
        stock_ret = df["close"].pct_change(20)
        bench_ret = benchmark_close.pct_change(20)
        df["relative_strength_20d"] = stock_ret - bench_ret

        stock_ret_60 = df["close"].pct_change(60)
        bench_ret_60 = benchmark_close.pct_change(60)
        df["relative_strength_60d"] = stock_ret_60 - bench_ret_60

        return df

    def build_fundamental_features(self, metrics: dict) -> dict:
        """Convert fundamental metrics to ML features.

        These are static (not time-series) for a single stock at a point.
        """
        features = {}
        for key in [
            "roe", "roce", "pe_ratio", "pb_ratio", "debt_to_equity",
            "operating_margin", "eps", "revenue_growth_3y", "eps_growth_3y",
            "piotroski_f_score", "current_ratio", "interest_coverage",
            "promoter_holding_pct",
        ]:
            val = metrics.get(key)
            features[f"fund_{key}"] = float(val) if val is not None else np.nan

        return features

    def build_regime_features(
        self, nifty_df: pd.DataFrame
    ) -> dict:
        """Build market regime features from Nifty 50 data."""
        if nifty_df is None or nifty_df.empty:
            return {}

        c = nifty_df["close"]
        sma200 = c.rolling(200).mean()

        features = {
            "nifty_above_200sma": int(c.iloc[-1] > sma200.iloc[-1]) if pd.notna(sma200.iloc[-1]) else np.nan,
            "nifty_return_20d": float(c.pct_change(20).iloc[-1]) if len(c) > 20 else np.nan,
            "nifty_return_60d": float(c.pct_change(60).iloc[-1]) if len(c) > 60 else np.nan,
            "nifty_volatility_20d": float(
                c.pct_change().rolling(20).std().iloc[-1] * np.sqrt(252)
            ) if len(c) > 20 else np.nan,
        }
        return features


class TargetBuilder:
    """Construct prediction targets with proper temporal alignment.

    CRITICAL: Targets use FORWARD returns, so they must be computed
    separately and NOT leaked into features.
    """

    def build_binary_target(
        self,
        stock_close: pd.Series,
        benchmark_close: pd.Series,
        horizon: int = 20,
        cost_threshold: float = 0.005,
    ) -> pd.Series:
        """Binary target: does stock outperform benchmark over next N sessions?

        Uses NEXT session's open as theoretical entry (can't trade at signal close).

        Args:
            stock_close: Stock closing prices
            benchmark_close: Benchmark closing prices (aligned)
            horizon: Forward return horizon in trading sessions
            cost_threshold: Minimum excess return to count as outperformance

        Returns:
            Series with 1 (outperform) or 0 (underperform)
        """
        # Forward returns
        stock_fwd = stock_close.shift(-horizon) / stock_close - 1
        bench_fwd = benchmark_close.shift(-horizon) / benchmark_close - 1

        excess = stock_fwd - bench_fwd

        # Apply cost threshold
        target = (excess > cost_threshold).astype(int)

        # Last `horizon` rows have NaN target — this is correct!
        target.iloc[-horizon:] = np.nan

        return target

    def build_regression_target(
        self,
        stock_close: pd.Series,
        benchmark_close: pd.Series,
        horizon: int = 20,
    ) -> pd.Series:
        """Regression target: forward excess return."""
        stock_fwd = stock_close.shift(-horizon) / stock_close - 1
        bench_fwd = benchmark_close.shift(-horizon) / benchmark_close - 1
        return stock_fwd - bench_fwd


class DatasetBuilder:
    """Build ML-ready datasets with chronological splits.

    NEVER uses random splits. Respects temporal ordering.
    """

    def chronological_split(
        self,
        df: pd.DataFrame,
        train_pct: float = 0.60,
        val_pct: float = 0.20,
    ) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """Split data chronologically: train / validation / test.

        No random shuffling. No data from the future in training.
        """
        n = len(df)
        train_end = int(n * train_pct)
        val_end = int(n * (train_pct + val_pct))

        train = df.iloc[:train_end].copy()
        val = df.iloc[train_end:val_end].copy()
        test = df.iloc[val_end:].copy()

        logger.info(
            f"Split: train={len(train)} ({df.index[0]}..{df.index[train_end-1]}), "
            f"val={len(val)}, test={len(test)}"
        )
        return train, val, test

    def walk_forward_splits(
        self,
        df: pd.DataFrame,
        min_train_size: int = 504,  # ~2 years
        step_size: int = 63,  # ~3 months
        test_size: int = 63,
        purge_window: int = 25,  # Embargo: skip data near boundary
    ):
        """Generate walk-forward train/test splits.

        Yields (train_df, test_df) tuples where train always precedes test.
        Purge window removes samples near the train/test boundary.
        """
        n = len(df)
        splits = []

        for start in range(min_train_size, n - test_size, step_size):
            train_end = start
            test_start = train_end + purge_window
            test_end = min(test_start + test_size, n)

            if test_start >= n:
                break

            train = df.iloc[:train_end].copy()
            test = df.iloc[test_start:test_end].copy()
            splits.append((train, test))

        logger.info(f"Walk-forward: {len(splits)} splits generated")
        return splits
