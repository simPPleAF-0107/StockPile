"""
StockPile — ML Feature Engineering & Chronological Validation

Point-in-time feature construction, target alignment, and purged
chronological/walk-forward dataset splitting. Zero look-ahead bias.
"""
from __future__ import annotations

import logging
from typing import Literal

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def _normalize_date_series(values: pd.Series | pd.Index) -> pd.Series:
    return pd.to_datetime(values).dt.normalize()


def _effective_ist_trading_date(published_at: pd.Series) -> pd.Series:
    """Convert publication timestamps to effective IST trading date (post-15:30 shifts +1 day)."""
    ts = pd.to_datetime(published_at, errors="coerce", utc=True)
    ist = ts.dt.tz_convert("Asia/Kolkata")
    past_close = (ist.dt.hour > 15) | ((ist.dt.hour == 15) & (ist.dt.minute >= 30))
    eff = ist.dt.tz_localize(None).dt.normalize()
    return eff + pd.to_timedelta(np.where(past_close, 1, 0), unit="D")


class FeatureBuilder:
    """Constructs causal ML features from OHLCV and point-in-time fundamental data."""

    def build_price_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """Build causal price-based features from OHLCV data sorted ascending by date."""
        df = df.copy()
        if "date" in df.columns:
            dt = pd.to_datetime(df["date"])
            if not dt.is_monotonic_increasing:
                df = df.assign(_sort_dt=dt).sort_values("_sort_dt", kind="mergesort").drop(
                    columns=["_sort_dt"]
                ).reset_index(drop=True)
        elif isinstance(df.index, pd.DatetimeIndex) and not df.index.is_monotonic_increasing:
            df = df.sort_index(kind="mergesort")

        c = pd.to_numeric(df["close"], errors="coerce").astype(float)
        h = pd.to_numeric(df["high"], errors="coerce").astype(float)
        lo = pd.to_numeric(df["low"], errors="coerce").astype(float)
        v = pd.to_numeric(df["volume"], errors="coerce").astype(float)

        c_pos = c.where(c > 0)

        # Log returns
        for period in [1, 5, 10, 20, 60, 120, 252]:
            ratio = c_pos / c_pos.shift(period)
            ratio = ratio.where(ratio > 0)
            df[f"return_{period}d"] = np.log(ratio)

        # Momentum
        df["roc_10"] = c_pos / c_pos.shift(10) - 1.0
        df["roc_20"] = c_pos / c_pos.shift(20) - 1.0
        df["momentum_12_1"] = df["return_252d"] - df["return_20d"]

        # Trend ratios
        sma20 = c.rolling(20).mean()
        sma50 = c.rolling(50).mean()
        sma200 = c.rolling(200).mean()

        df["price_sma20_ratio"] = c / sma20.replace(0, np.nan)
        df["price_sma50_ratio"] = c / sma50.replace(0, np.nan)
        df["price_sma200_ratio"] = c / sma200.replace(0, np.nan)
        df["sma20_sma200_ratio"] = sma20 / sma200.replace(0, np.nan)

        # Volatility
        log_ret = df["return_1d"]
        for period in [10, 20, 60]:
            df[f"volatility_{period}d"] = log_ret.rolling(period).std() * np.sqrt(252)

        # Parkinson volatility (requires valid 0 < low <= high)
        valid_hl = (h > 0) & (lo > 0) & (h >= lo)
        safe_ratio = np.where(valid_hl, h / lo, 1.0)
        log_hl_sq = pd.Series(
            np.where(valid_hl, np.log(safe_ratio) ** 2, np.nan),
            index=df.index,
            dtype=float,
        )
        park_var = (1.0 / (4.0 * 20.0 * np.log(2.0))) * log_hl_sq.rolling(20, min_periods=20).sum()
        df["parkinson_vol_20d"] = np.sqrt(park_var.clip(lower=0.0)) * np.sqrt(252)

        # Volume features
        avg_vol_20 = v.rolling(20).mean()
        df["relative_volume"] = v / avg_vol_20.replace(0, np.nan)
        df["volume_trend_5d"] = v.rolling(5).mean() / avg_vol_20.replace(0, np.nan)

        # Mean reversion
        df["zscore_20d"] = (c - sma20) / c.rolling(20).std().replace(0, np.nan)
        df["zscore_50d"] = (c - sma50) / c.rolling(50).std().replace(0, np.nan)

        # Bollinger %B
        bb_std = c.rolling(20).std()
        bb_upper = sma20 + 2 * bb_std
        bb_lower = sma20 - 2 * bb_std
        bb_range = bb_upper - bb_lower
        df["bollinger_pctb"] = (c - bb_lower) / bb_range.replace(0, np.nan)

        # RSI (Wilder smoothing; consistent 50/100 boundary handling)
        delta = c.diff()
        gain = delta.clip(lower=0.0)
        loss = (-delta).clip(lower=0.0)
        avg_gain = gain.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
        rsi_series = pd.Series(np.nan, index=df.index, dtype=float)
        valid_rsi = avg_gain.notna() & avg_loss.notna()
        flat_rsi = valid_rsi & (avg_gain == 0.0) & (avg_loss == 0.0)
        pure_up = valid_rsi & (avg_loss == 0.0) & (avg_gain > 0.0)
        normal_rsi = valid_rsi & (avg_loss > 0.0)
        rsi_series[flat_rsi] = 50.0
        rsi_series[pure_up] = 100.0
        rsi_series[normal_rsi] = 100.0 - (100.0 / (1.0 + avg_gain[normal_rsi] / avg_loss[normal_rsi]))
        df["rsi_14"] = rsi_series

        # MACD
        ema12 = c.ewm(span=12, adjust=False).mean()
        ema26 = c.ewm(span=26, adjust=False).mean()
        df["macd_value"] = ema12 - ema26

        # ADX
        plus_dm = h.diff()
        minus_dm = -lo.diff()
        plus_dm = plus_dm.where((plus_dm > minus_dm) & (plus_dm > 0), 0.0)
        minus_dm = minus_dm.where((minus_dm > plus_dm) & (minus_dm > 0), 0.0)

        prev_close = c.shift(1)
        tr = pd.concat([h - lo, (h - prev_close).abs(), (lo - prev_close).abs()], axis=1).max(axis=1)
        alpha = 1 / 14
        smoothed_tr = tr.ewm(alpha=alpha, min_periods=14, adjust=False).mean()
        smoothed_plus = plus_dm.ewm(alpha=alpha, min_periods=14, adjust=False).mean()
        smoothed_minus = minus_dm.ewm(alpha=alpha, min_periods=14, adjust=False).mean()

        plus_di = 100 * smoothed_plus / smoothed_tr.replace(0, np.nan)
        minus_di = 100 * smoothed_minus / smoothed_tr.replace(0, np.nan)
        di_sum = plus_di + minus_di
        dx = 100 * (plus_di - minus_di).abs() / di_sum.replace(0, np.nan)
        zero_di = (di_sum == 0) & smoothed_tr.notna() & (smoothed_tr > 0)
        dx = dx.where(~zero_di, 0.0)
        df["adx_14"] = dx.ewm(alpha=alpha, min_periods=14, adjust=False).mean()

        # ATR Ratio
        atr_14 = tr.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
        df["atr_ratio"] = atr_14 / c_pos

        # Drawdown from 52-week high
        high_252 = h.rolling(252, min_periods=200).max()
        df["drawdown_from_high"] = (c - high_252) / high_252.replace(0, np.nan)

        return df

    def build_relative_features(
        self, df: pd.DataFrame, benchmark_close: pd.Series
    ) -> pd.DataFrame:
        """Build causal relative-strength features aligned strictly by trading date."""
        df = df.copy()
        bench = pd.to_numeric(benchmark_close, errors="coerce").astype(float)

        if "date" in df.columns:
            dt = pd.to_datetime(df["date"])
            if not dt.is_monotonic_increasing:
                df = (
                    df.assign(_sort_dt=dt)
                    .sort_values("_sort_dt", kind="mergesort")
                    .drop(columns=["_sort_dt"])
                    .reset_index(drop=True)
                )
            stock_dates = pd.to_datetime(df["date"]).dt.normalize()
            if isinstance(bench.index, pd.DatetimeIndex):
                bench_dated = pd.Series(bench.values, index=bench.index.normalize()).sort_index()
                bench_dated = bench_dated[~bench_dated.index.duplicated(keep="last")]
            else:
                if len(bench) != len(df):
                    raise ValueError(
                        "benchmark_close must carry a DatetimeIndex when stock length differs"
                    )
                bench_dated = pd.Series(bench.values, index=stock_dates).sort_index()

            # Compute stock returns strictly in ascending chronological order
            stock_series = pd.Series(
                pd.to_numeric(df["close"], errors="coerce").values,
                index=stock_dates,
            ).sort_index()
            aligned_stock, aligned_bench = stock_series.align(bench_dated, join="inner")
            rs_20 = aligned_stock.pct_change(20, fill_method=None) - aligned_bench.pct_change(
                20, fill_method=None
            )
            rs_60 = aligned_stock.pct_change(60, fill_method=None) - aligned_bench.pct_change(
                60, fill_method=None
            )
            df["relative_strength_20d"] = rs_20.reindex(stock_dates).values
            df["relative_strength_60d"] = rs_60.reindex(stock_dates).values
            return df

        if not df.index.equals(bench.index):
            raise ValueError("df and benchmark_close indexes must match when 'date' column is absent")

        df["relative_strength_20d"] = df["close"].pct_change(20, fill_method=None) - bench.pct_change(
            20, fill_method=None
        )
        df["relative_strength_60d"] = df["close"].pct_change(60, fill_method=None) - bench.pct_change(
            60, fill_method=None
        )
        return df

    def build_fundamental_features(self, metrics: dict) -> dict:
        """Convert single-snapshot fundamental metrics to ML features for inference only."""
        features = {}
        for key in [
            "roe",
            "roce",
            "pe_ratio",
            "pb_ratio",
            "debt_to_equity",
            "operating_margin",
            "eps",
            "revenue_growth_3y",
            "eps_growth_3y",
            "piotroski_f_score",
            "current_ratio",
            "interest_coverage",
            "promoter_holding_pct",
        ]:
            val = metrics.get(key)
            features[f"fund_{key}"] = float(val) if val is not None else np.nan
        return features

    def build_point_in_time_fundamental_features(
        self,
        price_df: pd.DataFrame,
        fundamentals_df: pd.DataFrame,
        date_col: str = "date",
        published_col: str = "published_at",
        fallback_lag_days: int = 45,
    ) -> pd.DataFrame:
        """Merge fundamental statements point-in-time using `published_at` backward-asof."""
        out = price_df.copy()
        out["_pit_date"] = pd.to_datetime(out[date_col]).dt.normalize()
        out = out.sort_values("_pit_date", kind="mergesort").reset_index(drop=True)

        fund = fundamentals_df.copy()
        if published_col in fund.columns and fund[published_col].notna().any():
            eff_dates = _effective_ist_trading_date(fund[published_col])
        elif "period_end_date" in fund.columns:
            eff_dates = pd.to_datetime(fund["period_end_date"]).dt.normalize() + pd.Timedelta(
                days=fallback_lag_days
            )
        else:
            raise ValueError("fundamentals_df must contain published_at or period_end_date")

        fund["_eff_date"] = eff_dates
        fund = fund.dropna(subset=["_eff_date"]).sort_values("_eff_date", kind="mergesort")

        fund_keys = [
            "roe",
            "roce",
            "pe_ratio",
            "pb_ratio",
            "debt_to_equity",
            "operating_margin",
            "eps",
            "revenue_growth_3y",
            "eps_growth_3y",
            "piotroski_f_score",
            "current_ratio",
            "interest_coverage",
            "promoter_holding_pct",
        ]
        present_keys = [k for k in fund_keys if k in fund.columns]
        rename_map = {k: f"fund_{k}" for k in present_keys}
        slim_fund = fund[["_eff_date", *present_keys]].rename(columns=rename_map)

        merged = pd.merge_asof(
            out,
            slim_fund,
            left_on="_pit_date",
            right_on="_eff_date",
            direction="backward",
        )
        return merged.drop(columns=["_pit_date", "_eff_date"])

    def build_regime_feature_series(self, nifty_df: pd.DataFrame) -> pd.DataFrame:
        """Build causal date-aligned market regime feature series from Nifty 50 data."""
        if nifty_df is None or nifty_df.empty:
            return pd.DataFrame(
                columns=[
                    "nifty_above_200sma",
                    "nifty_return_20d",
                    "nifty_return_60d",
                    "nifty_volatility_20d",
                ]
            )

        work = nifty_df.copy()
        if "date" in work.columns:
            dt = pd.to_datetime(work["date"]).dt.normalize()
            if not dt.is_monotonic_increasing:
                work = work.assign(_dt=dt).sort_values("_dt", kind="mergesort").drop(
                    columns=["_dt"]
                ).reset_index(drop=True)

        c = pd.to_numeric(work["close"], errors="coerce").astype(float)
        sma200 = c.rolling(200).mean()
        above_200 = pd.Series(np.nan, index=work.index, dtype=float)
        valid_200 = sma200.notna() & c.notna()
        above_200.loc[valid_200] = (c.loc[valid_200] > sma200.loc[valid_200]).astype(float)

        out = pd.DataFrame(index=work.index)
        if "date" in work.columns:
            out["date"] = work["date"]
        out["nifty_above_200sma"] = above_200
        out["nifty_return_20d"] = c.pct_change(20, fill_method=None)
        out["nifty_return_60d"] = c.pct_change(60, fill_method=None)
        out["nifty_volatility_20d"] = (
            c.pct_change(fill_method=None).rolling(20).std() * np.sqrt(252)
        )
        return out

    def build_regime_features(self, nifty_df: pd.DataFrame) -> dict:
        """Build latest-bar market regime features for single-point inference."""
        series_df = self.build_regime_feature_series(nifty_df)
        if series_df.empty:
            return {}
        last = series_df.iloc[-1]
        return {
            "nifty_above_200sma": (
                int(last["nifty_above_200sma"])
                if pd.notna(last["nifty_above_200sma"])
                else np.nan
            ),
            "nifty_return_20d": (
                float(last["nifty_return_20d"])
                if pd.notna(last["nifty_return_20d"])
                else np.nan
            ),
            "nifty_return_60d": (
                float(last["nifty_return_60d"])
                if pd.notna(last["nifty_return_60d"])
                else np.nan
            ),
            "nifty_volatility_20d": (
                float(last["nifty_volatility_20d"])
                if pd.notna(last["nifty_volatility_20d"])
                else np.nan
            ),
        }


class TargetBuilder:
    """Construct prediction targets with strict forward-return isolation."""

    @staticmethod
    def _compute_forward_excess(
        stock_close: pd.Series,
        benchmark_close: pd.Series,
        horizon: int = 20,
        stock_open: pd.Series | None = None,
        benchmark_open: pd.Series | None = None,
        entry_mode: Literal["next_open", "close"] | None = None,
    ) -> pd.Series:
        if horizon < 1:
            raise ValueError("horizon must be >= 1")

        mode = entry_mode
        if mode is None:
            mode = "next_open" if (stock_open is not None and benchmark_open is not None) else "close"

        if mode == "next_open":
            if stock_open is None or benchmark_open is None:
                raise ValueError("entry_mode='next_open' requires stock_open and benchmark_open")
            s_entry = pd.to_numeric(stock_open, errors="coerce").shift(-1)
            b_entry = pd.to_numeric(benchmark_open, errors="coerce").shift(-1)
        elif mode == "close":
            s_entry = pd.to_numeric(stock_close, errors="coerce")
            b_entry = pd.to_numeric(benchmark_close, errors="coerce")
        else:
            raise ValueError(f"Invalid entry_mode: {entry_mode!r}")

        s_exit = pd.to_numeric(stock_close, errors="coerce").shift(-horizon)
        b_exit = pd.to_numeric(benchmark_close, errors="coerce").shift(-horizon)

        # Align strictly on index
        s_entry, b_entry = s_entry.align(b_entry, join="left")
        s_exit, b_exit = s_exit.align(b_exit, join="left")

        s_entry = s_entry.where(s_entry > 0)
        b_entry = b_entry.where(b_entry > 0)
        s_exit = s_exit.where(s_exit > 0)
        b_exit = b_exit.where(b_exit > 0)

        stock_fwd = s_exit / s_entry - 1.0
        bench_fwd = b_exit / b_entry - 1.0
        excess = stock_fwd - bench_fwd
        return excess.where(np.isfinite(excess))

    def build_binary_target(
        self,
        stock_close: pd.Series,
        benchmark_close: pd.Series,
        horizon: int = 20,
        cost_threshold: float = 0.005,
        stock_open: pd.Series | None = None,
        benchmark_open: pd.Series | None = None,
        entry_mode: Literal["next_open", "close"] | None = None,
    ) -> pd.Series:
        """Binary target preserving NaN on trailing horizon rows and interior missing bars."""
        excess = self._compute_forward_excess(
            stock_close=stock_close,
            benchmark_close=benchmark_close,
            horizon=horizon,
            stock_open=stock_open,
            benchmark_open=benchmark_open,
            entry_mode=entry_mode,
        )
        target = pd.Series(np.nan, index=excess.index, dtype=float)
        valid = excess.notna() & np.isfinite(excess)
        target.loc[valid] = (excess.loc[valid] > cost_threshold).astype(float)
        return target

    def build_regression_target(
        self,
        stock_close: pd.Series,
        benchmark_close: pd.Series,
        horizon: int = 20,
        stock_open: pd.Series | None = None,
        benchmark_open: pd.Series | None = None,
        entry_mode: Literal["next_open", "close"] | None = None,
    ) -> pd.Series:
        """Regression target: forward excess return with NaN preservation."""
        return self._compute_forward_excess(
            stock_close=stock_close,
            benchmark_close=benchmark_close,
            horizon=horizon,
            stock_open=stock_open,
            benchmark_open=benchmark_open,
            entry_mode=entry_mode,
        )


class DatasetBuilder:
    """Build ML-ready datasets with purged chronological splits."""

    def chronological_split(
        self,
        df: pd.DataFrame,
        train_pct: float = 0.60,
        val_pct: float = 0.20,
        purge_window: int = 20,
        date_col: str = "date",
    ) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """Split data chronologically with purged gaps between train/val and val/test."""
        if df is None or df.empty:
            raise ValueError("Cannot split an empty DataFrame")
        if purge_window < 0:
            raise ValueError("purge_window must be >= 0")
        if train_pct <= 0 or val_pct <= 0 or (train_pct + val_pct) >= 1.0:
            raise ValueError("Require train_pct > 0, val_pct > 0, and train_pct + val_pct < 1.0")

        if date_col in df.columns:
            norm_dates = pd.to_datetime(df[date_col]).dt.normalize()
            unique_dates = pd.Index(sorted(norm_dates.dropna().unique()))
            n_units = len(unique_dates)
            usable = n_units - 2 * purge_window
            if usable < 3:
                raise ValueError(
                    f"Insufficient unique dates ({n_units}) for purge_window={purge_window}"
                )

            n_train = max(1, int(usable * train_pct))
            n_val = max(1, int(usable * val_pct))
            if n_train + n_val >= usable:
                raise ValueError("Insufficient dates left for test split after purge")

            train_dates = set(unique_dates[:n_train])
            val_start = n_train + purge_window
            val_end = val_start + n_val
            val_dates = set(unique_dates[val_start:val_end])
            test_start = val_end + purge_window
            test_dates = set(unique_dates[test_start:])

            train = df.loc[norm_dates.isin(train_dates)].copy()
            val = df.loc[norm_dates.isin(val_dates)].copy()
            test = df.loc[norm_dates.isin(test_dates)].copy()
        else:
            n_units = len(df)
            usable = n_units - 2 * purge_window
            if usable < 3:
                raise ValueError(f"Insufficient rows ({n_units}) for purge_window={purge_window}")
            n_train = max(1, int(usable * train_pct))
            n_val = max(1, int(usable * val_pct))
            if n_train + n_val >= usable:
                raise ValueError("Insufficient rows left for test split after purge")

            val_start = n_train + purge_window
            val_end = val_start + n_val
            test_start = val_end + purge_window

            train = df.iloc[:n_train].copy()
            val = df.iloc[val_start:val_end].copy()
            test = df.iloc[test_start:].copy()

        logger.info(
            f"Purged split (purge={purge_window}): train={len(train)}, val={len(val)}, test={len(test)}"
        )
        return train, val, test

    def walk_forward_splits(
        self,
        df: pd.DataFrame,
        min_train_size: int = 504,
        step_size: int = 63,
        test_size: int = 63,
        purge_window: int = 25,
        horizon: int | None = None,
    ):
        """Generate 2-way purged walk-forward (train_df, test_df) splits."""
        if horizon is not None and purge_window < horizon:
            raise ValueError(f"purge_window ({purge_window}) must be >= horizon ({horizon})")
        if df is None or df.empty:
            return []

        n = len(df)
        splits = []
        for train_end in range(min_train_size, n - purge_window, step_size):
            test_start = train_end + purge_window
            test_end = min(test_start + test_size, n)
            if test_start >= n or test_end <= test_start:
                break
            splits.append((df.iloc[:train_end].copy(), df.iloc[test_start:test_end].copy()))

        logger.info(f"Walk-forward 2-way: {len(splits)} splits generated")
        return splits

    def walk_forward_train_val_test_splits(
        self,
        df: pd.DataFrame,
        min_train_size: int = 504,
        val_size: int = 63,
        test_size: int = 63,
        step_size: int = 63,
        purge_window: int = 25,
        horizon: int | None = None,
        date_col: str = "date",
    ) -> list[tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]]:
        """Generate 3-way purged walk-forward (train_df, val_df, test_df) splits."""
        if horizon is not None and purge_window < horizon:
            raise ValueError(f"purge_window ({purge_window}) must be >= horizon ({horizon})")
        if df is None or df.empty:
            return []

        splits: list[tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]] = []
        if date_col in df.columns and df[date_col].duplicated().any():
            norm_dates = pd.to_datetime(df[date_col]).dt.normalize()
            unique_dates = pd.Index(sorted(norm_dates.dropna().unique()))
            n_units = len(unique_dates)
            for train_end in range(
                min_train_size, n_units - (2 * purge_window + val_size), step_size
            ):
                val_start = train_end + purge_window
                val_end = val_start + val_size
                test_start = val_end + purge_window
                test_end = min(test_start + test_size, n_units)
                if test_start >= n_units or test_end <= test_start:
                    break
                tr_d = set(unique_dates[:train_end])
                va_d = set(unique_dates[val_start:val_end])
                te_d = set(unique_dates[test_start:test_end])
                splits.append((
                    df.loc[norm_dates.isin(tr_d)].copy(),
                    df.loc[norm_dates.isin(va_d)].copy(),
                    df.loc[norm_dates.isin(te_d)].copy(),
                ))
        else:
            n = len(df)
            for train_end in range(min_train_size, n - (2 * purge_window + val_size), step_size):
                val_start = train_end + purge_window
                val_end = val_start + val_size
                test_start = val_end + purge_window
                test_end = min(test_start + test_size, n)
                if test_start >= n or test_end <= test_start:
                    break
                splits.append((
                    df.iloc[:train_end].copy(),
                    df.iloc[val_start:val_end].copy(),
                    df.iloc[test_start:test_end].copy(),
                ))

        logger.info(f"Walk-forward 3-way: {len(splits)} splits generated")
        return splits
