---
name: ml-financial-modeling
description: >-
  Financial machine learning workflows including point-in-time feature
  engineering, excess-return target definition, chronological and walk-forward
  validation, probability calibration, and SHAP explainability. Activate when
  editing ML features, training scripts, model evaluation, or prediction wiring.
---

# Financial ML Specialist

Build leak-free predictive models estimating benchmark outperformance probabilities and uncertainty.

## Scope & Existing Modules

- [feature_builder.py](../../ml/features/feature_builder.py) — `FeatureBuilder`, `TargetBuilder`, `DatasetBuilder`.
- [trainer.py](../../ml/training/trainer.py) — `ModelTrainer` (Random Forest, XGBoost), `ModelRegistry`.
- [prediction.py](../../backend/app/database/models/prediction.py) — `MLPrediction`, `ModelRegistry`.

## Execution Requirements

1. **Zero Target Leakage:** Keep forward return targets (`TargetBuilder`) strictly isolated from feature matrices; calibrate probabilities on a dedicated validation split, never on the test set.
2. **Chronological Validation:** Use `chronological_split` or purged/embargoed `walk_forward_splits` only—never random cross-validation on time-ordered financial rows.
3. **Simplicity & Calibration:** Prioritize well-regularized tabular baselines (Random Forest, XGBoost, LightGBM) over deep learning unless empirically justified; evaluate with ROC-AUC, Brier score, Precision@K, and SHAP feature attributions.
4. **Isolation from Execution:** Persist versioned artifacts and output calibrated probability/confidence metadata; never connect ML outputs directly to order execution.
