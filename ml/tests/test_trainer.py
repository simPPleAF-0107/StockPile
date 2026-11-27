"""
StockPile — Stage 0.3 ModelTrainer & ModelRegistry Tests

Executed in the isolated Python 3.11 ML environment with scikit-learn, joblib, and xgboost.
"""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from ml.features.feature_builder import DatasetBuilder, FeatureBuilder, TargetBuilder
from ml.training.trainer import InsufficientDataError, ModelRegistry, ModelTrainer


def _make_ml_dataset(n: int = 850, seed: int = 42, include_fundamentals: bool = True) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2020-01-01", periods=n)
    bench_rets = rng.normal(0.0003, 0.01, n)
    bench_close = pd.Series(10000.0 * np.cumprod(1.0 + bench_rets), index=dates)
    bench_open = bench_close.shift(1).fillna(10000.0)

    # Weakly predictable signal + noise so both classes appear reliably
    stock_rets = bench_rets + rng.normal(0.0005, 0.015, n)
    stock_close = pd.Series(100.0 * np.cumprod(1.0 + stock_rets), index=dates)
    stock_open = stock_close * (1.0 + rng.normal(0.0, 0.002, n))
    high = np.maximum(stock_open, stock_close) * (1.0 + rng.uniform(0.001, 0.01, n))
    low = np.minimum(stock_open, stock_close) * (1.0 - rng.uniform(0.001, 0.01, n))
    volume = rng.integers(100_000, 1_000_000, n)

    df = pd.DataFrame({
        "date": dates,
        "open": stock_open.values,
        "high": high.values,
        "low": low.values,
        "close": stock_close.values,
        "volume": volume,
    })

    fb = FeatureBuilder()
    df = fb.build_price_features(df)
    df = fb.build_relative_features(df, bench_close)

    bench_df = pd.DataFrame({"date": dates, "close": bench_close.values})
    regime = fb.build_regime_feature_series(bench_df)
    for col in regime.columns:
        if col != "date":
            df[col] = regime[col].values

    if include_fundamentals:
        df["fund_roe"] = 18.0 + rng.normal(0, 1, n)
        df["fund_roce"] = 22.0 + rng.normal(0, 1, n)
        df["fund_pe_ratio"] = 20.0 + rng.normal(0, 2, n)
        df["fund_debt_to_equity"] = 0.4
        df["fund_operating_margin"] = 19.0
    else:
        df["fund_roe"] = np.nan
        df["fund_roce"] = np.nan
        df["fund_pe_ratio"] = np.nan
        df["fund_debt_to_equity"] = np.nan
        df["fund_operating_margin"] = np.nan

    tb = TargetBuilder()
    df["target"] = tb.build_binary_target(
        pd.Series(df["close"].values, index=dates),
        bench_close,
        horizon=20,
        cost_threshold=0.005,
        stock_open=pd.Series(df["open"].values, index=dates),
        benchmark_open=bench_open,
        entry_mode="next_open",
    ).values

    return df


class TestModelTrainerAntiLeakage:
    def test_rf_calibration_invariant_to_test_label_corruption(self, tmp_path):
        df = _make_ml_dataset(900, seed=42)
        db = DatasetBuilder()
        train_df, val_df, test_df = db.chronological_split(df, purge_window=20)

        trainer_a = ModelTrainer(model_dir=str(tmp_path / "a"), random_state=42, n_jobs=1)
        trainer_b = ModelTrainer(model_dir=str(tmp_path / "b"), random_state=42, n_jobs=1)

        res_a = trainer_a.train_random_forest(train_df, val_df=val_df, test_df=test_df)

        flipped_test = test_df.copy()
        valid_t = flipped_test["target"].notna()
        flipped_test.loc[valid_t, "target"] = 1.0 - flipped_test.loc[valid_t, "target"]
        res_b = trainer_b.train_random_forest(train_df, val_df=val_df, test_df=flipped_test)

        reg = ModelRegistry(model_dir=str(tmp_path / "a"))
        m_a = reg.load_model(res_a.artifact_path)
        m_b = reg.load_model(res_b.artifact_path)

        probe = val_df[res_a.active_features].dropna().iloc[:15]
        np.testing.assert_allclose(m_a.predict_proba(probe), m_b.predict_proba(probe), atol=1e-12)
        assert res_a.feature_importances == res_b.feature_importances

    def test_xgb_eval_set_and_calibration_invariant_to_test_label_corruption(self, tmp_path):
        df = _make_ml_dataset(900, seed=43)
        db = DatasetBuilder()
        train_df, val_df, test_df = db.chronological_split(df, purge_window=20)

        trainer_a = ModelTrainer(model_dir=str(tmp_path / "a"), random_state=42, n_jobs=1)
        trainer_b = ModelTrainer(model_dir=str(tmp_path / "b"), random_state=42, n_jobs=1)

        res_a = trainer_a.train_xgboost(train_df, val_df=val_df, test_df=test_df)

        flipped_test = test_df.copy()
        valid_t = flipped_test["target"].notna()
        flipped_test.loc[valid_t, "target"] = 1.0 - flipped_test.loc[valid_t, "target"]
        res_b = trainer_b.train_xgboost(train_df, val_df=val_df, test_df=flipped_test)

        reg = ModelRegistry(model_dir=str(tmp_path / "a"))
        m_a = reg.load_model(res_a.artifact_path)
        m_b = reg.load_model(res_b.artifact_path)

        probe = val_df[res_a.active_features].dropna().iloc[:15]
        np.testing.assert_allclose(m_a.predict_proba(probe), m_b.predict_proba(probe), atol=1e-12)
        assert res_a.feature_importances == res_b.feature_importances

        # Also verify early_stopping_rounds sub-split stays invariant to y_test corruption
        res_es_a = trainer_a.train_xgboost(
            train_df, val_df=val_df, test_df=test_df, early_stopping_rounds=10, version="es"
        )
        res_es_b = trainer_b.train_xgboost(
            train_df, val_df=val_df, test_df=flipped_test, early_stopping_rounds=10, version="es"
        )
        assert res_es_a.feature_importances == res_es_b.feature_importances

        # Skewed validation split where second half has single class must disable early stopping safely
        va_skew = val_df.copy()
        mid = len(va_skew) // 2
        valid_first = va_skew.iloc[:mid]["target"].notna()
        valid_second = va_skew.iloc[mid:]["target"].notna()
        va_skew.loc[va_skew.index[:mid][valid_first], "target"] = 1.0
        va_skew.loc[va_skew.index[:mid][valid_first][:10], "target"] = 0.0
        va_skew.loc[va_skew.index[mid:][valid_second], "target"] = 0.0
        res_skew = trainer_a.train_xgboost(
            train_df, val_df=va_skew, test_df=test_df, early_stopping_rounds=5, version="skew"
        )
        assert res_skew.status in ("diagnostic_only", "trained")
        assert any("early stopping disabled" in w.lower() for w in res_skew.warnings)

    def test_trainer_rejects_overlapping_or_reversed_splits(self, tmp_path):
        df = _make_ml_dataset(600, seed=10)
        tr = df.iloc[:300].copy()
        va = df.iloc[290:400].copy()  # overlaps train
        te = df.iloc[420:550].copy()
        trainer = ModelTrainer(model_dir=str(tmp_path))
        with pytest.raises(ValueError, match="chronological"):
            trainer.train_random_forest(tr, te, val_df=va)


class TestSmallDatasetAndGates:
    def test_400_row_dataset_with_252d_features_fails_gracefully(self, tmp_path):
        df = _make_ml_dataset(400, seed=55)
        tr, va, te = DatasetBuilder().chronological_split(df, purge_window=20)
        trainer = ModelTrainer(model_dir=str(tmp_path), random_state=42, n_jobs=1)
        # With drop_sparse_features=True, 252d/200d warmup features are excluded cleanly;
        # run is explicitly marked diagnostic_only (never production-valid).
        diag = trainer.train_random_forest(tr, te, val_df=va)
        assert diag.status == "diagnostic_only"
        assert diag.is_production_valid is False
        assert "momentum_12_1" in diag.excluded_features

        # With drop_sparse_features=False (or tiny 200-row dataset), hard gate triggers cleanly
        with pytest.raises(InsufficientDataError):
            trainer.train_random_forest(
                tr, te, val_df=va, drop_sparse_features=False, raise_on_insufficient=True
            )

        res = trainer.train_random_forest(
            tr, te, val_df=va, drop_sparse_features=False, raise_on_insufficient=False
        )
        assert res.status == "insufficient_data"
        assert res.is_production_valid is False
        assert res.insufficient_evidence is True
        assert res.artifact_path == ""

        # 200-row dataset fails the 60/30/30 engineering floor even with sparse-feature dropping
        df_tiny = _make_ml_dataset(200, seed=56)
        tr_t, va_t, te_t = DatasetBuilder().chronological_split(df_tiny, purge_window=20)
        res_tiny = trainer.train_random_forest(tr_t, te_t, val_df=va_t)
        assert res_tiny.status == "insufficient_data"
        assert res_tiny.is_production_valid is False
        assert res_tiny.artifact_path == ""

    def test_missing_optional_fundamentals_excluded_cleanly(self, tmp_path):
        df = _make_ml_dataset(900, seed=60, include_fundamentals=False)
        tr, va, te = DatasetBuilder().chronological_split(df, purge_window=20)
        trainer = ModelTrainer(model_dir=str(tmp_path), random_state=42, n_jobs=1)
        res = trainer.train_random_forest(tr, te, val_df=va)
        assert res.training_rows > 0
        assert "fund_roe" in res.excluded_features
        assert "fund_roe" not in res.active_features

    def test_single_class_split_rejected(self, tmp_path):
        df = _make_ml_dataset(600, seed=70)
        tr, va, te = DatasetBuilder().chronological_split(df, purge_window=20)
        va_one = va.copy()
        va_one.loc[va_one["target"].notna(), "target"] = 0.0
        trainer = ModelTrainer(model_dir=str(tmp_path))
        res = trainer.train_random_forest(tr, te, val_df=va_one)
        assert res.status == "insufficient_data"
        assert res.is_production_valid is False

    def test_diagnostic_sigmoid_vs_production_isotonic_and_registry(self, tmp_path):
        # Diagnostic run: ~180 rows after warmup/purge -> sigmoid, diagnostic_only, blocked from active promotion
        df_small = _make_ml_dataset(520, seed=80)
        tr_s, va_s, te_s = DatasetBuilder().chronological_split(df_small, purge_window=20)
        trainer = ModelTrainer(model_dir=str(tmp_path / "diag"), random_state=42, n_jobs=1)
        diag_res = trainer.train_random_forest(tr_s, te_s, val_df=va_s)
        assert diag_res.status == "diagnostic_only"
        assert diag_res.is_production_valid is False
        assert diag_res.calibration_method == "sigmoid"

        reg = ModelRegistry(model_dir=str(tmp_path / "diag"))
        with pytest.raises(ValueError, match="production"):
            reg.register(diag_res, activate=True)

        # Larger run meeting engineering sample floors (>=504 train, >=126 val/test)
        df_big = _make_ml_dataset(1400, seed=81)
        tr_b, va_b, te_b = DatasetBuilder().chronological_split(df_big, purge_window=20)
        trainer_b = ModelTrainer(model_dir=str(tmp_path / "prod"), random_state=42, n_jobs=1)
        prod_res = trainer_b.train_random_forest(tr_b, te_b, val_df=va_b)
        assert prod_res.calibration_method == "isotonic"
        assert prod_res.val_rows >= 126
        assert prod_res.model_name == "stockpile_random_forest"
        assert datetime.fromisoformat(prod_res.trained_at).tzinfo is not None
        assert prod_res.train_date_range != ""
        assert prod_res.test_date_range != ""
        assert prod_res.train_positive_rate is not None

    def test_precision_top10_none_below_10_samples_and_reproducibility(self, tmp_path):
        df = _make_ml_dataset(900, seed=90)
        tr, va, te = DatasetBuilder().chronological_split(df, purge_window=20)

        t1 = ModelTrainer(model_dir=str(tmp_path / "r1"), random_state=42, n_jobs=1)
        t2 = ModelTrainer(model_dir=str(tmp_path / "r2"), random_state=42, n_jobs=1)
        r1 = t1.train_random_forest(tr, te, val_df=va)
        r2 = t2.train_random_forest(tr, te, val_df=va)
        assert r1.roc_auc == r2.roc_auc
        assert r1.brier_score == r2.brier_score
        assert r1.feature_importances == r2.feature_importances

        reg = ModelRegistry(model_dir=str(tmp_path / "r1"))
        reg.register(r1, activate=False)
        model = reg.load_model(r1.artifact_path)
        pred = reg.predict(model, te[r1.active_features].dropna().iloc[:1], expected_features=r1.active_features)
        assert 0.0 <= pred["outperformance_probability"] <= 1.0
        assert isinstance(pred["prediction_confidence"], float)
        assert "confidence_band" in pred

        # Precision@10 must be None when < 10 test rows are evaluated
        tiny_res = t1._evaluate(
            pd.Series([1, 0, 1, 0, 1, 0, 1, 0]),
            np.linspace(0.1, 0.9, 8),
            model.estimator,
            r1.active_features,
            "random_forest",
            "v1",
            100,
            20,
            8,
        )
        assert tiny_res.precision_top10 is None
