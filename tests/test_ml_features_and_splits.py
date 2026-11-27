"""
StockPile — Stage 0.3 ML Feature, Target & Split Integrity Tests

Runs in the core Python 3.11 environment (numpy/pandas only).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ml.features.feature_builder import DatasetBuilder, FeatureBuilder, TargetBuilder


def _make_price_df(n: int = 350, seed: int = 42, start: str = "2023-01-02") -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, periods=n)
    rets = rng.normal(0.0005, 0.015, n)
    close = 100.0 * np.cumprod(1.0 + rets)
    open_ = close * (1.0 + rng.normal(0.0, 0.003, n))
    high = np.maximum(open_, close) * (1.0 + rng.uniform(0.001, 0.015, n))
    low = np.minimum(open_, close) * (1.0 - rng.uniform(0.001, 0.015, n))
    volume = rng.integers(50_000, 1_000_000, n)
    return pd.DataFrame({
        "date": dates,
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    })


class TestFeatureBuilder:
    def test_prefix_invariance_price_relative_and_regime(self):
        stock = _make_price_df(400, seed=7)
        bench = _make_price_df(400, seed=11)

        fb = FeatureBuilder()
        # Prefix [0..299]
        p_pre = fb.build_price_features(stock.iloc[:300].copy())
        p_pre = fb.build_relative_features(p_pre, bench.iloc[:300].set_index("date")["close"])
        reg_pre = fb.build_regime_feature_series(bench.iloc[:300].copy())

        # Shock future rows [300..399]
        stock_shock = stock.copy()
        bench_shock = bench.copy()
        stock_shock.loc[300:, ["open", "high", "low", "close"]] *= 5.0
        bench_shock.loc[300:, ["open", "high", "low", "close"]] *= 0.2

        p_full = fb.build_price_features(stock_shock)
        p_full = fb.build_relative_features(p_full, bench_shock.set_index("date")["close"])
        reg_full = fb.build_regime_feature_series(bench_shock)

        feature_cols = [c for c in p_pre.columns if c not in ("date", "open", "high", "low", "close", "volume")]
        pd.testing.assert_frame_equal(
            p_pre[feature_cols].reset_index(drop=True),
            p_full.iloc[:300][feature_cols].reset_index(drop=True),
        )
        pd.testing.assert_frame_equal(
            reg_pre.reset_index(drop=True),
            reg_full.iloc[:300].reset_index(drop=True),
        )

    def test_unsorted_input_sorted_before_features(self):
        df = _make_price_df(120, seed=3)
        fb = FeatureBuilder()
        asc = fb.build_price_features(df)
        desc = fb.build_price_features(df.iloc[::-1].copy())
        pd.testing.assert_frame_equal(asc.reset_index(drop=True), desc.reset_index(drop=True))

    def test_parkinson_vol_masks_zero_negative_and_inverted_hl(self):
        df = _make_price_df(60, seed=5)
        df.loc[30, "low"] = 0.0
        df.loc[35, "low"] = -2.0
        df.loc[40, "high"] = df.loc[40, "low"] - 1.0  # inverted high < low
        feat = FeatureBuilder().build_price_features(df)
        pv = feat["parkinson_vol_20d"]
        assert not np.isinf(pv.dropna()).any()
        assert pd.isna(pv.iloc[30])
        assert pd.isna(pv.iloc[35])
        assert pd.isna(pv.iloc[40])

    def test_rsi_14_flat_and_pure_gain(self):
        dates = pd.bdate_range("2024-01-01", periods=30)
        flat = pd.DataFrame({
            "date": dates,
            "open": [100.0] * 30,
            "high": [101.0] * 30,
            "low": [99.0] * 30,
            "close": [100.0] * 30,
            "volume": [100_000] * 30,
        })
        up = flat.copy()
        up["close"] = np.arange(100.0, 130.0)
        up["high"] = up["close"] + 1.0
        up["low"] = up["close"] - 1.0

        fb = FeatureBuilder()
        assert np.allclose(fb.build_price_features(flat)["rsi_14"].iloc[14:], 50.0)
        assert np.allclose(fb.build_price_features(up)["rsi_14"].iloc[14:], 100.0)

    def test_relative_features_align_by_date_not_position(self):
        bench = _make_price_df(100, seed=1)
        # Drop 5 middle calendar sessions from stock
        stock = bench.drop(index=[30, 31, 32, 33, 34]).copy()
        stock["close"] = stock["close"] * 1.10  # constant +10% level, identical returns
        fb = FeatureBuilder()
        rel = fb.build_relative_features(stock, bench.set_index("date")["close"])
        # Because returns match on aligned dates, relative strength should be ~0.0
        valid = rel["relative_strength_20d"].dropna()
        assert len(valid) > 0
        assert np.allclose(valid.values, 0.0, atol=1e-12)

        # Direct call on descending OHLCV must sort chronologically (never compute backwards)
        desc = stock.iloc[::-1].copy()
        rel_desc = fb.build_relative_features(desc, bench.set_index("date")["close"])
        pd.testing.assert_frame_equal(rel.reset_index(drop=True), rel_desc.reset_index(drop=True))

    def test_point_in_time_fundamentals_respect_published_at(self):
        price = _make_price_df(90, seed=2, start="2024-03-01")
        fundamentals = pd.DataFrame([
            {
                "period_end_date": "2023-12-31",
                "published_at": "2024-02-10T10:00:00+05:30",
                "roe": 15.0,
            },
            {
                "period_end_date": "2024-03-31",
                # Post-15:30 IST close on Friday 2024-05-24 -> effective Monday 2024-05-27
                "published_at": "2024-05-24T16:15:00+05:30",
                "roe": 24.0,
            },
        ])
        fb = FeatureBuilder()
        merged = fb.build_point_in_time_fundamental_features(price, fundamentals)
        before = merged.loc[merged["date"] < pd.Timestamp("2024-05-24"), "fund_roe"]
        same_day_post_close = merged.loc[merged["date"] == pd.Timestamp("2024-05-24"), "fund_roe"]
        after = merged.loc[merged["date"] >= pd.Timestamp("2024-05-27"), "fund_roe"]
        assert (before == 15.0).all()
        assert (same_day_post_close == 15.0).all()
        assert (after == 24.0).all()


class TestTargetBuilder:
    def test_next_open_formula_and_nan_preservation(self):
        n = 20
        dates = pd.bdate_range("2024-01-01", periods=n)
        s_open = pd.Series(np.full(n, 100.0), index=dates)
        s_close = pd.Series(np.full(n, 95.0), index=dates)
        # At t=0: entry=open[1]=100, exit=close[5]=120 => +20%
        s_close.iloc[5] = 120.0
        # Inject an interior NaN at bar 7 (affects t=2 exit and t=6 entry)
        s_close.iloc[7] = np.nan
        b_open = pd.Series(np.full(n, 100.0), index=dates)
        b_close = pd.Series(np.full(n, 100.0), index=dates)

        tb = TargetBuilder()
        reg = tb.build_regression_target(
            s_close,
            b_close,
            horizon=5,
            stock_open=s_open,
            benchmark_open=b_open,
            entry_mode="next_open",
        )
        bin_t = tb.build_binary_target(
            s_close,
            b_close,
            horizon=5,
            cost_threshold=0.005,
            stock_open=s_open,
            benchmark_open=b_open,
            entry_mode="next_open",
        )
        assert reg.iloc[0] == pytest.approx(0.20, abs=1e-9)
        assert bin_t.iloc[0] == 1.0
        # Interior NaN must stay NaN (not coerced to 0!)
        assert pd.isna(reg.iloc[2])
        assert pd.isna(bin_t.iloc[2])
        # Trailing horizon rows must stay NaN
        assert bin_t.iloc[-5:].isna().all()

        # Requesting next_open without open series must raise ValueError
        with pytest.raises(ValueError):
            tb.build_binary_target(s_close, b_close, horizon=5, entry_mode="next_open")


class TestDatasetBuilder:
    def test_chronological_split_enforces_purge_gap_and_date_grouping(self):
        dates = pd.bdate_range("2023-01-02", periods=200)
        # 2-symbol panel sharing identical dates
        df = pd.concat([
            pd.DataFrame({"date": dates, "symbol": "AAA", "x": np.arange(200)}),
            pd.DataFrame({"date": dates, "symbol": "BBB", "x": np.arange(200)}),
        ]).sort_values(["date", "symbol"]).reset_index(drop=True)

        db = DatasetBuilder()
        train, val, test = db.chronological_split(df, train_pct=0.60, val_pct=0.20, purge_window=20)
        train_dates = pd.Index(sorted(train["date"].unique()))
        val_dates = pd.Index(sorted(val["date"].unique()))
        test_dates = pd.Index(sorted(test["date"].unique()))

        assert train_dates.max() < val_dates.min()
        assert val_dates.max() < test_dates.min()
        # At least 20 unique trading dates purged between adjacent splits
        all_dates = pd.Index(sorted(df["date"].unique()))
        assert all_dates.get_loc(val_dates.min()) - all_dates.get_loc(train_dates.max()) > 20
        assert all_dates.get_loc(test_dates.min()) - all_dates.get_loc(val_dates.max()) > 20

        with pytest.raises(ValueError):
            db.chronological_split(df.iloc[:0])

    def test_walk_forward_splits_three_way_purged_and_boundary_exact(self):
        # Exact length for 1 full fold: 504 + 25 + 63 + 25 + 63 = 680
        n = 680
        df = _make_price_df(n, seed=9)
        db = DatasetBuilder()
        folds = db.walk_forward_train_val_test_splits(
            df,
            min_train_size=504,
            val_size=63,
            test_size=63,
            step_size=63,
            purge_window=25,
            horizon=20,
        )
        assert len(folds) == 1
        tr, va, te = folds[0]
        assert len(tr) == 504
        assert len(va) == 63
        assert len(te) == 63
        assert va.index.min() - tr.index.max() == 26
        assert te.index.min() - va.index.max() == 26

        # Reject purge_window < horizon
        with pytest.raises(ValueError):
            db.walk_forward_train_val_test_splits(df, purge_window=10, horizon=20)
