"""
ArthNex AI — ML Model Training

XGBoost and Random Forest for stock prediction with
chronological validation, calibration, and SHAP explainability.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    brier_score_loss,
    classification_report,
    roc_auc_score,
)

logger = logging.getLogger(__name__)

# Default feature columns
DEFAULT_FEATURES = [
    "return_5d", "return_20d", "return_60d",
    "momentum_12_1", "rsi_14", "macd_value", "adx_14",
    "atr_ratio", "relative_volume", "volume_trend_5d",
    "price_sma20_ratio", "price_sma50_ratio", "price_sma200_ratio",
    "volatility_20d", "zscore_20d", "bollinger_pctb",
    "drawdown_from_high", "relative_strength_20d",
    "fund_roe", "fund_roce", "fund_pe_ratio",
    "fund_debt_to_equity", "fund_operating_margin",
    "nifty_above_200sma", "nifty_return_20d", "nifty_volatility_20d",
]


@dataclass
class TrainResult:
    """Results from a model training run."""
    model_name: str
    model_version: str
    algorithm: str
    roc_auc: Optional[float] = None
    brier_score: Optional[float] = None
    precision_top10: Optional[float] = None
    classification_report: Optional[str] = None
    feature_importances: dict = field(default_factory=dict)
    training_rows: int = 0
    test_rows: int = 0
    train_date_range: str = ""
    test_date_range: str = ""
    trained_at: str = ""
    artifact_path: str = ""


class ModelTrainer:
    """Train, evaluate, and persist prediction models."""

    def __init__(
        self,
        features: Optional[list[str]] = None,
        model_dir: str = "ml/artifacts",
    ):
        self.features = features or DEFAULT_FEATURES
        self.model_dir = Path(model_dir)
        self.model_dir.mkdir(parents=True, exist_ok=True)

    def _prepare_data(
        self, df: pd.DataFrame, target_col: str = "target"
    ) -> tuple[pd.DataFrame, pd.Series]:
        """Prepare feature matrix and target, dropping NaN rows."""
        available = [f for f in self.features if f in df.columns]
        if not available:
            raise ValueError("No features found in DataFrame")

        subset = df[available + [target_col]].dropna()
        X = subset[available]
        y = subset[target_col]
        return X, y

    def train_random_forest(
        self,
        train_df: pd.DataFrame,
        test_df: pd.DataFrame,
        target_col: str = "target",
        version: str = "v1",
    ) -> TrainResult:
        """Train Random Forest baseline model."""
        X_train, y_train = self._prepare_data(train_df, target_col)
        X_test, y_test = self._prepare_data(test_df, target_col)

        model = RandomForestClassifier(
            n_estimators=500,
            max_depth=8,
            min_samples_leaf=20,
            n_jobs=-1,
            random_state=42,
            class_weight="balanced",
        )
        model.fit(X_train, y_train)

        # Calibrate
        calibrated = CalibratedClassifierCV(
            model, method="isotonic", cv="prefit"
        )
        calibrated.fit(X_test, y_test)

        # Evaluate
        y_prob = calibrated.predict_proba(X_test)[:, 1]
        result = self._evaluate(
            y_test, y_prob, model, X_train.columns.tolist(),
            "random_forest", version, len(X_train), len(X_test),
        )

        # Save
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
    ) -> TrainResult:
        """Train XGBoost primary model."""
        try:
            from xgboost import XGBClassifier
        except ImportError:
            logger.error("XGBoost not installed")
            return TrainResult(model_name="xgboost", model_version=version, algorithm="xgboost")

        X_train, y_train = self._prepare_data(train_df, target_col)
        X_test, y_test = self._prepare_data(test_df, target_col)

        # Scale pos weight for class imbalance
        neg_count = (y_train == 0).sum()
        pos_count = (y_train == 1).sum()
        scale_pos = neg_count / pos_count if pos_count > 0 else 1.0

        model = XGBClassifier(
            n_estimators=500,
            max_depth=4,
            learning_rate=0.03,
            subsample=0.8,
            colsample_bytree=0.8,
            scale_pos_weight=scale_pos,
            eval_metric="auc",
            random_state=42,
            n_jobs=-1,
        )

        model.fit(
            X_train, y_train,
            eval_set=[(X_test, y_test)],
            verbose=False,
        )

        # Calibrate
        calibrated = CalibratedClassifierCV(
            model, method="isotonic", cv="prefit"
        )
        calibrated.fit(X_test, y_test)

        y_prob = calibrated.predict_proba(X_test)[:, 1]
        result = self._evaluate(
            y_test, y_prob, model, X_train.columns.tolist(),
            "xgboost", version, len(X_train), len(X_test),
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
        test_size: int,
    ) -> TrainResult:
        """Evaluate model and compute metrics."""
        result = TrainResult(
            model_name=f"arthnex_{algorithm}",
            model_version=version,
            algorithm=algorithm,
            training_rows=train_size,
            test_rows=test_size,
            trained_at=datetime.utcnow().isoformat(),
        )

        try:
            result.roc_auc = round(float(roc_auc_score(y_true, y_prob)), 4)
        except Exception:
            result.roc_auc = None

        try:
            result.brier_score = round(float(brier_score_loss(y_true, y_prob)), 4)
        except Exception:
            result.brier_score = None

        # Precision@10 (top 10 predictions)
        top_10_idx = np.argsort(y_prob)[-10:]
        if len(top_10_idx) > 0:
            result.precision_top10 = round(
                float(y_true.iloc[top_10_idx].mean()), 4
            )

        # Feature importances
        if hasattr(model, "feature_importances_"):
            imp = model.feature_importances_
            result.feature_importances = {
                name: round(float(val), 4)
                for name, val in sorted(
                    zip(feature_names, imp), key=lambda x: -x[1]
                )[:20]
            }

        y_pred = (y_prob > 0.5).astype(int)
        result.classification_report = classification_report(
            y_true, y_pred, output_dict=False, zero_division=0
        )

        logger.info(
            f"Model {algorithm} {version}: AUC={result.roc_auc}, "
            f"Brier={result.brier_score}, P@10={result.precision_top10}"
        )
        return result


class ModelRegistry:
    """Track and manage trained model artifacts."""

    def __init__(self, model_dir: str = "ml/artifacts"):
        self.model_dir = Path(model_dir)
        self.model_dir.mkdir(parents=True, exist_ok=True)
        self._registry_path = self.model_dir / "registry.json"

    def load_model(self, artifact_path: str):
        """Load a trained model from disk."""
        path = Path(artifact_path)
        if not path.exists():
            raise FileNotFoundError(f"Model artifact not found: {artifact_path}")
        return joblib.load(path)

    def predict(
        self, model, features: pd.DataFrame
    ) -> dict:
        """Generate prediction using loaded model.

        Returns:
            dict with probability, expected_return_proxy, confidence
        """
        try:
            prob = model.predict_proba(features)[:, 1]
            return {
                "outperformance_probability": round(float(prob[0]), 4),
                "confidence": "high" if prob[0] > 0.65 or prob[0] < 0.35 else "medium"
                if prob[0] > 0.55 or prob[0] < 0.45 else "low",
                "model_output": float(prob[0]),
            }
        except Exception as e:
            logger.error(f"Prediction failed: {e}")
            return {
                "outperformance_probability": None,
                "confidence": "failed",
                "error": str(e),
            }
