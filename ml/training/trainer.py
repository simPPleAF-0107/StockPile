"""
StockPile — ML Model Training & Registry

XGBoost and Random Forest for stock outperformance prediction with strict
chronological train/validation/test isolation, validation-only calibration,
and explicit engineering & production-validity gates.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import joblib
import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    classification_report,
    log_loss,
    roc_auc_score,
)

try:
    from sklearn.frozen import FrozenEstimator
except ImportError:  # pragma: no cover - fallback for sklearn < 1.6
    FrozenEstimator = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

DEFAULT_FEATURES = [
    "return_5d",
    "return_20d",
    "return_60d",
    "momentum_12_1",
    "rsi_14",
    "macd_value",
    "adx_14",
    "atr_ratio",
    "relative_volume",
    "volume_trend_5d",
    "price_sma20_ratio",
    "price_sma50_ratio",
    "price_sma200_ratio",
    "volatility_20d",
    "zscore_20d",
    "bollinger_pctb",
    "drawdown_from_high",
    "relative_strength_20d",
    "fund_roe",
    "fund_roce",
    "fund_pe_ratio",
    "fund_debt_to_equity",
    "fund_operating_margin",
    "nifty_above_200sma",
    "nifty_return_20d",
    "nifty_volatility_20d",
]

CORE_PRICE_FEATURES = (
    "return_5d",
    "return_20d",
    "rsi_14",
    "volatility_20d",
    "price_sma20_ratio",
)


class InsufficientDataError(ValueError):
    """Raised when splits lack minimum samples or class counts for safe ML training."""


class PrefitClassifierAdapter(ClassifierMixin, BaseEstimator):
    """Sklearn-tag-compatible wrapper enabling FrozenEstimator calibration on XGBoost."""

    def __init__(self, estimator):
        self.estimator = estimator

    @property
    def classes_(self):
        return np.asarray(self.estimator.classes_)

    def fit(self, features, target=None):
        return self

    def predict(self, features):
        return self.estimator.predict(features)

    def predict_proba(self, features):
        return self.estimator.predict_proba(features)

    def __sklearn_is_fitted__(self) -> bool:
        return True


@dataclass
class TrainResult:
    """Results from a model training run."""

    model_name: str
    model_version: str
    algorithm: str
    roc_auc: float | None = None
    brier_score: float | None = None
    precision_top10: float | None = None
    classification_report: str | None = None
    feature_importances: dict = field(default_factory=dict)
    training_rows: int = 0
    test_rows: int = 0
    train_date_range: str = ""
    test_date_range: str = ""
    trained_at: str = ""
    artifact_path: str = ""
    val_rows: int = 0
    val_date_range: str = ""
    calibration_method: str = ""
    status: str = "insufficient_data"
    is_production_valid: bool = False
    active_features: list[str] = field(default_factory=list)
    excluded_features: list[str] = field(default_factory=list)
    train_positive_rate: float | None = None
    val_positive_rate: float | None = None
    test_positive_rate: float | None = None
    class_counts: dict = field(default_factory=dict)
    pr_auc: float | None = None
    brier_skill_score: float | None = None
    log_loss: float | None = None
    warnings: list[str] = field(default_factory=list)
    data_coverage: float = 0.0
    insufficient_evidence: bool = False
    missing_fields: list[str] = field(default_factory=list)
    data_quality: dict = field(default_factory=dict)


class ModelTrainer:
    """Train, calibrate on validation data, evaluate on untouched test data, and persist models."""

    MIN_DIAGNOSTIC_TRAIN = 60
    MIN_DIAGNOSTIC_VAL = 30
    MIN_DIAGNOSTIC_TEST = 30
    MIN_CLASS_PER_SPLIT = 5

    MIN_PROD_TRAIN = 504
    MIN_PROD_VAL = 126
    MIN_PROD_TEST = 126
    MIN_PROD_CLASS_TRAIN = 50
    MIN_PROD_CLASS_EVAL = 20

    def __init__(
        self,
        features: list[str] | None = None,
        model_dir: str = "ml/artifacts",
        random_state: int = 42,
        n_jobs: int = 1,
        calibration: Literal["auto", "sigmoid", "isotonic"] = "auto",
    ):
        self.features = list(features or DEFAULT_FEATURES)
        self.model_dir = Path(model_dir)
        self.model_dir.mkdir(parents=True, exist_ok=True)
        self.random_state = int(random_state)
        self.n_jobs = int(n_jobs)
        self.calibration = calibration

    @staticmethod
    def _extract_dates(df: pd.DataFrame) -> pd.Series | None:
        if "date" in df.columns:
            return pd.to_datetime(df["date"]).dt.normalize()
        if isinstance(df.index, pd.DatetimeIndex):
            return pd.Series(df.index.normalize(), index=df.index)
        return None

    @staticmethod
    def _format_date_range(dates: pd.Series | None) -> str:
        if dates is None or dates.empty or dates.isna().all():
            return ""
        return f"{dates.min().date().isoformat()}..{dates.max().date().isoformat()}"

    def _validate_chronological_splits(
        self,
        train_df: pd.DataFrame,
        val_df: pd.DataFrame,
        test_df: pd.DataFrame,
    ) -> tuple[str, str, str]:
        tr_d = self._extract_dates(train_df)
        va_d = self._extract_dates(val_df)
        te_d = self._extract_dates(test_df)

        if tr_d is not None and va_d is not None and te_d is not None:
            if not tr_d.empty and not va_d.empty and tr_d.max() >= va_d.min():
                raise ValueError(
                    f"Splits violate chronological order: train max ({tr_d.max()}) >= val min ({va_d.min()})"
                )
            if not va_d.empty and not te_d.empty and va_d.max() >= te_d.min():
                raise ValueError(
                    f"Splits violate chronological order: val max ({va_d.max()}) >= test min ({te_d.min()})"
                )
        return (
            self._format_date_range(tr_d),
            self._format_date_range(va_d),
            self._format_date_range(te_d),
        )

    def _select_active_features(
        self,
        train_df: pd.DataFrame,
        target_col: str,
        min_coverage: float = 0.50,
    ) -> tuple[list[str], list[str]]:
        """Select features strictly from train_df without inspecting val/test."""
        present = [f for f in self.features if f in train_df.columns]
        if not present:
            raise ValueError("No features found in train_df")

        valid_target = train_df[target_col].notna() & np.isfinite(
            pd.to_numeric(train_df[target_col], errors="coerce")
        )
        tr_sub = train_df.loc[valid_target]
        if tr_sub.empty:
            return [], list(self.features)

        active: list[str] = []
        excluded: list[str] = [f for f in self.features if f not in train_df.columns]
        for col in present:
            cov = float(tr_sub[col].notna().mean())
            if cov >= min_coverage:
                active.append(col)
            else:
                excluded.append(col)
        return active, excluded

    def _prepare_data(
        self,
        df: pd.DataFrame,
        target_col: str = "target",
        feature_cols: list[str] | None = None,
    ) -> tuple[pd.DataFrame, pd.Series]:
        """Prepare clean feature matrix and finite binary target."""
        cols = feature_cols if feature_cols is not None else [f for f in self.features if f in df.columns]
        if not cols:
            raise ValueError("No active features found in DataFrame")

        subset = df[cols + [target_col]].copy()
        subset[target_col] = pd.to_numeric(subset[target_col], errors="coerce")
        subset = subset.replace([np.inf, -np.inf], np.nan).dropna()
        features_df = subset[cols].astype(float)
        target_ser = subset[target_col].astype(int)
        return features_df, target_ser

    @staticmethod
    def _carve_val_from_train(
        train_df: pd.DataFrame,
        purge_window: int = 20,
        val_frac: float = 0.20,
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Purged chronological validation holdout carved strictly from train_df."""
        n = len(train_df)
        if n <= purge_window + 2:
            return train_df.iloc[:0].copy(), train_df.iloc[:0].copy()
        usable = n - purge_window
        n_val = max(1, int(usable * val_frac))
        n_tr = usable - n_val
        return train_df.iloc[:n_tr].copy(), train_df.iloc[n_tr + purge_window :].copy()

    def _check_feasibility(
        self,
        y_train: pd.Series,
        y_val: pd.Series,
        y_test: pd.Series,
        active_features: list[str],
    ) -> tuple[bool, bool, list[str], dict]:
        """Check diagnostic feasibility and production-validity gates."""
        warnings: list[str] = []
        tr_counts = {0: int((y_train == 0).sum()), 1: int((y_train == 1).sum())}
        va_counts = {0: int((y_val == 0).sum()), 1: int((y_val == 1).sum())}
        te_counts = {0: int((y_test == 0).sum()), 1: int((y_test == 1).sum())}
        class_counts = {"train": tr_counts, "val": va_counts, "test": te_counts}

        feasible = True
        if len(y_train) < self.MIN_DIAGNOSTIC_TRAIN:
            feasible = False
            warnings.append(f"train_rows={len(y_train)} < minimum {self.MIN_DIAGNOSTIC_TRAIN}")
        if len(y_val) < self.MIN_DIAGNOSTIC_VAL:
            feasible = False
            warnings.append(f"val_rows={len(y_val)} < minimum {self.MIN_DIAGNOSTIC_VAL}")
        if len(y_test) < self.MIN_DIAGNOSTIC_TEST:
            feasible = False
            warnings.append(f"test_rows={len(y_test)} < minimum {self.MIN_DIAGNOSTIC_TEST}")

        for split_name, counts in class_counts.items():
            if min(counts[0], counts[1]) < self.MIN_CLASS_PER_SPLIT:
                feasible = False
                warnings.append(
                    f"{split_name} min class count={min(counts[0], counts[1])} < {self.MIN_CLASS_PER_SPLIT}"
                )

        if not any(f in active_features for f in CORE_PRICE_FEATURES):
            feasible = False
            warnings.append("Missing core price features required for valid training")

        prod_valid = feasible
        if prod_valid:
            if len(y_train) < self.MIN_PROD_TRAIN:
                prod_valid = False
                warnings.append(
                    f"Diagnostic only: train_rows={len(y_train)} < production floor {self.MIN_PROD_TRAIN}"
                )
            if len(y_val) < self.MIN_PROD_VAL or len(y_test) < self.MIN_PROD_TEST:
                prod_valid = False
                warnings.append(
                    f"Diagnostic only: val/test rows ({len(y_val)}/{len(y_test)}) < production floor {self.MIN_PROD_VAL}"
                )
            if min(tr_counts[0], tr_counts[1]) < self.MIN_PROD_CLASS_TRAIN:
                prod_valid = False
                warnings.append("Diagnostic only: insufficient minority class samples in train split")
            if (
                min(va_counts[0], va_counts[1]) < self.MIN_PROD_CLASS_EVAL
                or min(te_counts[0], te_counts[1]) < self.MIN_PROD_CLASS_EVAL
            ):
                prod_valid = False
                warnings.append("Diagnostic only: insufficient minority class samples in val/test splits")

        return feasible, prod_valid, warnings, class_counts

    def _calibrate_on_val(
        self,
        model,
        x_val: pd.DataFrame,
        y_val: pd.Series,
    ) -> tuple[CalibratedClassifierCV, str]:
        """Calibrate probabilities strictly on validation data (never test_df)."""
        min_cls = min(int((y_val == 0).sum()), int((y_val == 1).sum()))
        if self.calibration == "auto":
            method = "isotonic" if (len(y_val) >= 200 and min_cls >= 25) else "sigmoid"
        else:
            method = self.calibration

        if FrozenEstimator is not None:
            base = model if isinstance(model, RandomForestClassifier) else PrefitClassifierAdapter(model)
            calibrated = CalibratedClassifierCV(FrozenEstimator(base), method=method)
        else:  # pragma: no cover - sklearn < 1.6 fallback
            calibrated = CalibratedClassifierCV(model, method=method, cv="prefit")

        calibrated.fit(x_val, y_val)
        return calibrated, method

    def _build_insufficient_result(
        self,
        algorithm: str,
        version: str,
        warnings: list[str],
        active_features: list[str],
        excluded_features: list[str],
        class_counts: dict,
        tr_rows: int,
        va_rows: int,
        te_rows: int,
        tr_range: str,
        va_range: str,
        te_range: str,
    ) -> TrainResult:
        cov = len(active_features) / len(self.features) if self.features else 0.0
        return TrainResult(
            model_name=f"stockpile_{algorithm}",
            model_version=version,
            algorithm=algorithm,
            training_rows=tr_rows,
            val_rows=va_rows,
            test_rows=te_rows,
            train_date_range=tr_range,
            val_date_range=va_range,
            test_date_range=te_range,
            trained_at=datetime.now(UTC).isoformat(),
            status="insufficient_data",
            is_production_valid=False,
            active_features=active_features,
            excluded_features=excluded_features,
            class_counts=class_counts,
            warnings=warnings,
            data_coverage=round(cov, 4),
            insufficient_evidence=True,
            missing_fields=list(excluded_features),
            data_quality={
                "sufficient": False,
                "train_rows": tr_rows,
                "val_rows": va_rows,
                "test_rows": te_rows,
            },
        )

    def _resolve_splits_and_features(
        self,
        train_df: pd.DataFrame,
        test_df: pd.DataFrame,
        val_df: pd.DataFrame | None,
        target_col: str,
        drop_sparse_features: bool,
    ):
        prep_warnings: list[str] = []
        if val_df is None:
            train_work, val_work = self._carve_val_from_train(train_df)
            prep_warnings.append("val_df omitted; carved purged validation holdout from train_df")
        else:
            train_work, val_work = train_df, val_df

        tr_range, va_range, te_range = self._validate_chronological_splits(
            train_work, val_work, test_df
        )

        if drop_sparse_features:
            active_features, excluded_features = self._select_active_features(
                train_work, target_col, min_coverage=0.50
            )
            if excluded_features:
                prep_warnings.append(
                    f"Excluded sparse/absent features (<50% train coverage): {excluded_features}"
                )
        else:
            active_features = [f for f in self.features if f in train_work.columns]
            excluded_features = [f for f in self.features if f not in train_work.columns]

        if not active_features:
            return (
                None,
                None,
                None,
                None,
                None,
                None,
                active_features,
                excluded_features,
                tr_range,
                va_range,
                te_range,
                prep_warnings,
            )

        x_train, y_train = self._prepare_data(train_work, target_col, active_features)
        x_val, y_val = self._prepare_data(val_work, target_col, active_features)
        x_test, y_test = self._prepare_data(test_df, target_col, active_features)
        return (
            x_train,
            y_train,
            x_val,
            y_val,
            x_test,
            y_test,
            active_features,
            excluded_features,
            tr_range,
            va_range,
            te_range,
            prep_warnings,
        )

    def train_random_forest(
        self,
        train_df: pd.DataFrame,
        test_df: pd.DataFrame,
        target_col: str = "target",
        version: str = "v1",
        val_df: pd.DataFrame | None = None,
        drop_sparse_features: bool = True,
        raise_on_insufficient: bool = False,
    ) -> TrainResult:
        """Train Random Forest, calibrate on validation split, and evaluate on test split."""
        (
            x_train,
            y_train,
            x_val,
            y_val,
            x_test,
            y_test,
            active_features,
            excluded_features,
            tr_range,
            va_range,
            te_range,
            prep_warnings,
        ) = self._resolve_splits_and_features(
            train_df, test_df, val_df, target_col, drop_sparse_features
        )

        if x_train is None:
            msg = ["No usable features with >= 50% coverage in train_df"]
            if raise_on_insufficient:
                raise InsufficientDataError("; ".join(msg))
            return self._build_insufficient_result(
                "random_forest",
                version,
                prep_warnings + msg,
                [],
                excluded_features,
                {},
                0,
                0,
                0,
                tr_range,
                va_range,
                te_range,
            )

        feasible, prod_valid, gate_warnings, class_counts = self._check_feasibility(
            y_train, y_val, y_test, active_features
        )
        all_warnings = prep_warnings + gate_warnings
        if not feasible:
            if raise_on_insufficient:
                raise InsufficientDataError("; ".join(all_warnings))
            return self._build_insufficient_result(
                "random_forest",
                version,
                all_warnings,
                active_features,
                excluded_features,
                class_counts,
                len(x_train),
                len(x_val),
                len(x_test),
                tr_range,
                va_range,
                te_range,
            )

        min_leaf = 20 if len(x_train) >= 200 else max(5, len(x_train) // 10)
        model = RandomForestClassifier(
            n_estimators=500,
            max_depth=8,
            min_samples_leaf=min_leaf,
            n_jobs=self.n_jobs,
            random_state=self.random_state,
            class_weight="balanced",
        )
        model.fit(x_train, y_train)

        calibrated, cal_method = self._calibrate_on_val(model, x_val, y_val)
        y_prob = calibrated.predict_proba(x_test)[:, 1]

        result = self._evaluate(
            y_test,
            y_prob,
            model,
            x_train.columns.tolist(),
            "random_forest",
            version,
            len(x_train),
            len(x_val),
            len(x_test),
            y_train=y_train,
            y_val=y_val,
            tr_range=tr_range,
            va_range=va_range,
            te_range=te_range,
            cal_method=cal_method,
            active_features=active_features,
            excluded_features=excluded_features,
            class_counts=class_counts,
            prod_valid=prod_valid,
            warnings=all_warnings,
        )

        artifact_path = self.model_dir / f"rf_{version}.joblib"
        joblib.dump(calibrated, artifact_path)
        result.artifact_path = str(artifact_path)
        return result

    def train_xgboost(
        self,
        train_df: pd.DataFrame,
        test_df: pd.DataFrame,
        target_col: str = "target",
        version: str = "v1",
        val_df: pd.DataFrame | None = None,
        drop_sparse_features: bool = True,
        raise_on_insufficient: bool = False,
        early_stopping_rounds: int | None = None,
    ) -> TrainResult:
        """Train XGBoost, monitor/calibrate strictly on validation split, evaluate on test split."""
        try:
            from xgboost import XGBClassifier
        except ImportError:
            logger.error("XGBoost not installed")
            return TrainResult(
                model_name="stockpile_xgboost",
                model_version=version,
                algorithm="xgboost",
                warnings=["XGBoost not installed"],
                insufficient_evidence=True,
            )

        (
            x_train,
            y_train,
            x_val,
            y_val,
            x_test,
            y_test,
            active_features,
            excluded_features,
            tr_range,
            va_range,
            te_range,
            prep_warnings,
        ) = self._resolve_splits_and_features(
            train_df, test_df, val_df, target_col, drop_sparse_features
        )

        if x_train is None:
            msg = ["No usable features with >= 50% coverage in train_df"]
            if raise_on_insufficient:
                raise InsufficientDataError("; ".join(msg))
            return self._build_insufficient_result(
                "xgboost",
                version,
                prep_warnings + msg,
                [],
                excluded_features,
                {},
                0,
                0,
                0,
                tr_range,
                va_range,
                te_range,
            )

        feasible, prod_valid, gate_warnings, class_counts = self._check_feasibility(
            y_train, y_val, y_test, active_features
        )
        all_warnings = prep_warnings + gate_warnings
        if not feasible:
            if raise_on_insufficient:
                raise InsufficientDataError("; ".join(all_warnings))
            return self._build_insufficient_result(
                "xgboost",
                version,
                all_warnings,
                active_features,
                excluded_features,
                class_counts,
                len(x_train),
                len(x_val),
                len(x_test),
                tr_range,
                va_range,
                te_range,
            )

        neg_count = int((y_train == 0).sum())
        pos_count = int((y_train == 1).sum())
        scale_pos = neg_count / pos_count if pos_count > 0 else 1.0

        xgb_kwargs: dict = {
            "n_estimators": 500,
            "max_depth": 4,
            "learning_rate": 0.03,
            "subsample": 0.8,
            "colsample_bytree": 0.8,
            "scale_pos_weight": scale_pos,
            "eval_metric": "auc",
            "random_state": self.random_state,
            "n_jobs": self.n_jobs,
        }

        use_early_stopping = False
        if early_stopping_rounds is not None:
            if len(x_val) >= 60:
                mid = len(x_val) // 2
                y_es = y_val.iloc[:mid]
                y_cal = y_val.iloc[mid:]
                es_min_cls = min(int((y_es == 0).sum()), int((y_es == 1).sum()))
                cal_min_cls = min(int((y_cal == 0).sum()), int((y_cal == 1).sum()))
                if es_min_cls >= self.MIN_CLASS_PER_SPLIT and cal_min_cls >= self.MIN_CLASS_PER_SPLIT:
                    use_early_stopping = True
            if use_early_stopping:
                xgb_kwargs["early_stopping_rounds"] = int(early_stopping_rounds)
            else:
                all_warnings.append(
                    "Validation split too small or imbalanced to isolate early stopping from "
                    "calibration; early stopping disabled to preserve leakage-free calibration"
                )

        model = XGBClassifier(**xgb_kwargs)

        if use_early_stopping:
            mid = len(x_val) // 2
            x_es, y_es = x_val.iloc[:mid], y_val.iloc[:mid]
            x_cal, y_cal = x_val.iloc[mid:], y_val.iloc[mid:]
            model.fit(x_train, y_train, eval_set=[(x_es, y_es)], verbose=False)
            calibrated, cal_method = self._calibrate_on_val(model, x_cal, y_cal)
        else:
            model.fit(x_train, y_train, verbose=False)
            calibrated, cal_method = self._calibrate_on_val(model, x_val, y_val)

        y_prob = calibrated.predict_proba(x_test)[:, 1]
        result = self._evaluate(
            y_test,
            y_prob,
            model,
            x_train.columns.tolist(),
            "xgboost",
            version,
            len(x_train),
            len(x_val),
            len(x_test),
            y_train=y_train,
            y_val=y_val,
            tr_range=tr_range,
            va_range=va_range,
            te_range=te_range,
            cal_method=cal_method,
            active_features=active_features,
            excluded_features=excluded_features,
            class_counts=class_counts,
            prod_valid=prod_valid,
            warnings=all_warnings,
        )

        artifact_path = self.model_dir / f"xgb_{version}.joblib"
        joblib.dump(calibrated, artifact_path)
        result.artifact_path = str(artifact_path)
        return result

    def _evaluate(
        self,
        y_true: pd.Series,
        y_prob: np.ndarray,
        model,
        feature_names: list[str],
        algorithm: str,
        version: str,
        train_size: int,
        val_size: int,
        test_size: int,
        *,
        y_train: pd.Series | None = None,
        y_val: pd.Series | None = None,
        tr_range: str = "",
        va_range: str = "",
        te_range: str = "",
        cal_method: str = "",
        active_features: list[str] | None = None,
        excluded_features: list[str] | None = None,
        class_counts: dict | None = None,
        prod_valid: bool = False,
        warnings: list[str] | None = None,
    ) -> TrainResult:
        """Evaluate calibrated model strictly on held-out test set."""
        active = active_features if active_features is not None else list(feature_names)
        excluded = excluded_features or []
        cov = len(active) / len(self.features) if self.features else 1.0
        warn_list = list(warnings or [])
        if prod_valid:
            warn_list.append(
                "Single-split engineering floors passed; multi-fold walk-forward stability and "
                "cost-adjusted backtest remain required before live research promotion"
            )

        result = TrainResult(
            model_name=f"stockpile_{algorithm}",
            model_version=version,
            algorithm=algorithm,
            training_rows=train_size,
            val_rows=val_size,
            test_rows=test_size,
            train_date_range=tr_range,
            val_date_range=va_range,
            test_date_range=te_range,
            trained_at=datetime.now(UTC).isoformat(),
            calibration_method=cal_method,
            status="trained" if prod_valid else "diagnostic_only",
            is_production_valid=prod_valid,
            active_features=active,
            excluded_features=excluded,
            train_positive_rate=(
                round(float(y_train.mean()), 4) if y_train is not None and len(y_train) else None
            ),
            val_positive_rate=(
                round(float(y_val.mean()), 4) if y_val is not None and len(y_val) else None
            ),
            test_positive_rate=round(float(y_true.mean()), 4) if len(y_true) else None,
            class_counts=class_counts or {},
            warnings=warn_list,
            data_coverage=round(cov, 4),
            insufficient_evidence=False,
            missing_fields=list(excluded),
            data_quality={
                "sufficient": True,
                "production_valid": prod_valid,
                "train_rows": train_size,
                "val_rows": val_size,
                "test_rows": test_size,
            },
        )

        if y_true.nunique() > 1:
            result.roc_auc = round(float(roc_auc_score(y_true, y_prob)), 4)
            result.pr_auc = round(float(average_precision_score(y_true, y_prob)), 4)

        brier = float(brier_score_loss(y_true, y_prob))
        result.brier_score = round(brier, 4)
        p_base = float(y_true.mean())
        baseline_brier = p_base * (1.0 - p_base)
        if baseline_brier > 0:
            result.brier_skill_score = round(1.0 - brier / baseline_brier, 4)
        result.log_loss = round(
            float(log_loss(y_true, np.clip(y_prob, 1e-6, 1 - 1e-6), labels=[0, 1])), 4
        )

        if len(y_prob) >= 10:
            top_10_idx = np.argsort(-y_prob, kind="mergesort")[:10]
            result.precision_top10 = round(float(y_true.iloc[top_10_idx].mean()), 4)
        else:
            result.precision_top10 = None

        if hasattr(model, "feature_importances_"):
            imp = model.feature_importances_
            result.feature_importances = {
                name: round(float(val), 4)
                for name, val in sorted(zip(feature_names, imp), key=lambda x: (-x[1], x[0]))[:20]
            }

        y_pred = (y_prob > 0.5).astype(int)
        result.classification_report = classification_report(
            y_true, y_pred, output_dict=False, zero_division=0
        )

        logger.info(
            f"Model {algorithm} {version} ({result.status}): AUC={result.roc_auc}, "
            f"Brier={result.brier_score}, P@10={result.precision_top10}"
        )
        return result


class ModelRegistry:
    """Track, validate, and manage trained model artifacts."""

    def __init__(self, model_dir: str = "ml/artifacts"):
        self.model_dir = Path(model_dir)
        self.model_dir.mkdir(parents=True, exist_ok=True)
        self._registry_path = self.model_dir / "registry.json"

    def register(self, result: TrainResult, activate: bool = False) -> dict:
        """Persist training metadata to registry.json, blocking non-production active promotion."""
        if activate and not result.is_production_valid:
            raise ValueError(
                f"Cannot promote non-production model ({result.status}) to active registry"
            )
        entries: list[dict] = []
        if self._registry_path.exists():
            entries = json.loads(self._registry_path.read_text(encoding="utf-8"))

        if activate:
            for item in entries:
                if item.get("model_name") == result.model_name:
                    item["is_active"] = False

        record = {
            "model_name": result.model_name,
            "model_version": result.model_version,
            "algorithm": result.algorithm,
            "status": result.status,
            "is_production_valid": result.is_production_valid,
            "is_active": activate,
            "artifact_path": result.artifact_path,
            "trained_at": result.trained_at,
            "active_features": result.active_features,
            "calibration_method": result.calibration_method,
            "metrics": {
                "roc_auc": result.roc_auc,
                "brier_score": result.brier_score,
                "pr_auc": result.pr_auc,
                "precision_top10": result.precision_top10,
            },
        }
        entries.append(record)
        self._registry_path.write_text(json.dumps(entries, indent=2), encoding="utf-8")
        return record

    def load_model(self, artifact_path: str):
        """Load a trained model from disk."""
        path = Path(artifact_path)
        if not path.exists():
            raise FileNotFoundError(f"Model artifact not found: {artifact_path}")
        return joblib.load(path)

    def predict(
        self,
        model,
        features: pd.DataFrame,
        expected_features: list[str] | None = None,
    ) -> dict:
        """Generate prediction with schema validation and numeric confidence."""
        try:
            input_df = features
            if expected_features is not None:
                missing = [f for f in expected_features if f not in features.columns]
                if missing:
                    raise ValueError(f"Missing expected features: {missing}")
                input_df = features[expected_features]
            prob = float(model.predict_proba(input_df)[:, 1][0])
            confidence_num = round(abs(prob - 0.5) * 2.0, 4)
            band = (
                "high"
                if prob > 0.65 or prob < 0.35
                else "medium"
                if prob > 0.55 or prob < 0.45
                else "low"
            )
            return {
                "outperformance_probability": round(prob, 4),
                "prediction_confidence": confidence_num,
                "confidence_band": band,
                "model_output": prob,
            }
        except Exception as e:
            logger.error(f"Prediction failed: {e}")
            return {
                "outperformance_probability": None,
                "prediction_confidence": None,
                "confidence_band": "failed",
                "error": str(e),
            }
