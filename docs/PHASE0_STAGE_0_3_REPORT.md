# StockPile — Phase 0 Stage 0.3 Report: Financial Engine, Risk & ML Correctness

**Date:** 2026-11-28  
**Status:** Complete (Independent QA Approved; Awaiting Stage 0.4 Authorization)  
**Operating Mode:** `PAPER` only (`INR 5,000` initial capital; live trading & production providers untouched)  
**Database Migration State:** `52711de87331 (head)` (no schema changes required in Stage 0.3)

---

## 1. Executive Summary

Stage 0.3 completed a full specialist methodology audit (`quant-researcher`, `ml-engineer`, `backend-architect`), established deterministic known-answer and anti-leakage tests before modifying formulas, corrected all mathematical, missing-data, risk-alignment, and ML leakage bugs across the analytical engines and `ml/` pipeline, and passed independent read-only QA/security re-verification with **0 Critical / 0 High / 0 Medium / 0 Open Code Findings**.

Post-final-edit verification results:
- **Core Suite (`.venv`, Python `3.11.9`):** `130 passed in 2.01s` (`0` failed, `0` skipped)
- **ML Trainer Suite (disposable `%TEMP%\stockpile-ml-venv`, Python `3.11.9`):** `8 passed in 10.05s` (`0` failed, `0` skipped)
- **QA Re-Verification (read-only):** Core `130 passed in 1.92s`, ML `8 passed in 10.00s` (**APPROVED**)
- **Lint (`ruff check`) across all 16 Stage 0.3 files:** `All checks passed!` (`0` errors)
- **Type Check (`mypy --explicit-package-bases`) across 8 Stage 0.3 source files:** `Success: no issues found in 8 source files`
- **Bytecode (`compileall -q backend ml tests`):** `COMPILEALL_OK`

---

## 2. Workstream Corrections Summary

### 2.1 Fundamental & Composite Scoring ([fundamental/engine.py](file:///d:/Projects/StockPile/backend/app/engines/fundamental/engine.py), [scoring/engine.py](file:///d:/Projects/StockPile/backend/app/engines/scoring/engine.py))
- **UnboundLocalError & Multi-Period Growth:** Unconditionally resolved `years` via `_resolve_growth_span` across sorted annual statements (using `period_end_date` deltas `/ 365.25`, `fiscal_year` deltas, or `len - 1` fallback with explicit warning), eliminating the EPS-only `UnboundLocalError` and preventing mixed quarterly/annual CAGR distortion.
- **Piotroski F-Score Integrity (`piotroski_f_score` + `piotroski_f_score_detailed`):** Preserved backward-compatible integer `piotroski_f_score(current, previous) -> int` (`0` on `{}`) while introducing `PiotroskiResult` tracking `raw_score`, `evaluable_criteria` (0–9), `missing_criteria`, `proxies_used`, `normalized_score_0_100` (`None` when `< 5` evaluable criteria), and `insufficient_evidence`. Removed the unconditional `+1` no-dilution bonus, removed all silent `or 0` coercions, disclosed `free_cash_flow`/`roe`/`debt_to_equity`/`operating_margin` proxies explicitly, supported boolean/numeric `new_shares_issued`, and removed raw-revenue substitution on `F9` (`asset_turnover` strictly requires `asset_turnover` or `revenue / total_assets`).
- **Altman Z''-Score & Missing-Evidence Semantics:** Excluded Financial Services/Banking/NBFCs (`None` + warning), removed `0.5 * total_assets` liability fabrication and `0` defaults, removed neutral-`50` empty-statement dimension inflation (`None` returned when primary metrics are absent), implemented per-metric peer valuation ranking (`>= 3` valid peers, cleanly falling back to `SECTOR_BENCHMARKS`), and aligned `EXPECTED_METRICS` (`14` fields) in `data_quality`.
- **`CompositeScorer`:** Preserved `30/25/20/10/15` weights and `80/65/45/25/0` thresholds (`WEAK -> WATCH`), added finite `[0, 100]` validation accepting `numbers.Real | Decimal` (excluding `bool`), enforced non-short-circuiting multi-veto collection with full `scores`/`data_quality` population, and required `effective_weight >= 0.50` and `scores_available >= 2` to block single low-weight signals from issuing `STRONG_BUY`.

### 2.2 Technical & Quantitative Factors ([technical/engine.py](file:///d:/Projects/StockPile/backend/app/engines/technical/engine.py), [scorer.py](file:///d:/Projects/StockPile/backend/app/engines/technical/scorer.py), [quant/factors.py](file:///d:/Projects/StockPile/backend/app/engines/quant/factors.py))
- **`supertrend()` & Indicators:** Preserved `NaN` across ATR warmup, initialized first valid bar (`+1` with `final_lower` if `close > basic_upper`, else `-1` with `final_upper`), maintained clamped `final_upper` / `final_lower` bands, and transitioned strictly via explicit `prev_dir` (eliminating float equality against unclamped bands). Fixed `rsi()` boundaries (`50.0` flat, `100.0` pure uptrend), defaulted `ichimoku()` to `causal=True` (`chikou_bullish`, zero future shift), fixed `<200`-bar trend/evidence without false 200-SMA claims, date-aligned `relative_strength_vs_benchmark`, and reconciled `TechnicalScorer` keys (`bb_bandwidth`, `bb_percent_b`, 52-week fallback) and directional volume confirmation.
- **Quantitative Factors:** Guarded `_safe_pct_rank` against `< 2` cross-sections (`NaN` instead of `1.0`), eliminated `.fillna(0.5)` in `MultiFactorModel.score` in favor of renormalization only when `avail_weight >= 0.50`, replaced additive `12-1` momentum with compounded `(1+R12)/(1+R1) - 1`, standardized `compute_quality_factor` percentile ranking, fixed `MomentumStrategy.cross_sectional_momentum` explicit `input_type` / `skip_recent == 0` / rank direction (`1.0 = strongest`), added NaN/stale-VIX guards in `MarketRegime.detect`, and implemented stationary (`-1 < beta < 0`) intercept OLS in `MeanReversionAnalyzer.half_life`.

### 2.3 ML Pipeline & Leakage Isolation ([ml/features/feature_builder.py](file:///d:/Projects/StockPile/ml/features/feature_builder.py), [ml/training/trainer.py](file:///d:/Projects/StockPile/ml/training/trainer.py))
- **Validation-Only Calibration & Split Isolation:** Moved `CalibratedClassifierCV` (using `FrozenEstimator` plus `PrefitClassifierAdapter` for `xgboost==2.1.3` / `scikit-learn==1.6.1` compatibility) and XGBoost `eval_set` strictly onto `val_df`, enforcing chronological date separation (`train < val < test`), `train_df`-only feature selection (`>= 50%` coverage), and safe early-stopping partition guards (disabling early stopping with warning whenever validation halves lack `>= 5` samples per class).
- **Causal Features, Targets & Purged Splits:** Enforced ascending date sorting across `build_price_features`, `build_relative_features`, and `build_regime_feature_series`; masked non-positive/inverted bars in `parkinson_vol_20d`; added `build_point_in_time_fundamental_features` (`published_at` backward-asof with post-15:30 IST shift); aligned `TargetBuilder` `next_open` vs `close` semantics with full interior/trailing `NaN` preservation; enforced `purge_window >= horizon` across `chronological_split` (date-grouped) and 3-way `walk_forward_train_val_test_splits`.
- **Diagnostic vs. Production Gates:** Enforced `>= 60/30/30` rows and `>= 5` samples per class (`InsufficientDataError` / `status="insufficient_data"` below floor) vs `>= 504/126/126` rows and `>= 50/20/20` per class (`status="diagnostic_only"`, `is_production_valid=False`, blocked from active `ModelRegistry` promotion below floor), updated UTC timestamps and `stockpile_` naming, and returned `precision_top10 = None` below `10` test samples.

### 2.4 Risk Engine ([risk/engine.py](file:///d:/Projects/StockPile/backend/app/engines/risk/engine.py))
- **Hard Gates:** Preserved `settings` policy defaults (`0.5%`, `20%`, `35%`, `5%`, `10%`), fixed `__init__` `0.0 or default` falsy bug, added Gate 0 numeric/capital sanity (`numbers.Real | Decimal` / `numbers.Integral`), and made Gate 3 (`stop_loss` long-only bounds) and Gate 8 (`avg_daily_volume is None` / `<= 0` / `< 10,000`) fail-closed.
- **Portfolio Risk & Cash Yield Assumption:** Aligned `returns_df` weights strictly by `instrument_id` (sorting weights strictly inside `concentration`), preserved explicit `cash_balance` on empty holdings, documented `cash` as an assumed `0%` yield asset when cash interest is unavailable (`warnings` + `data_quality["cash_yield_assumed"] = 0.0`), and verified volatility, 95%/99% historical VaR, 95% CVaR, Sharpe, full-sample LPM2 Sortino, $W_0 = 1.0$-anchored drawdown, and Nifty beta.

---

## 3. Environment Configuration & Test Breakdown

| Environment | Exact Package Configuration | Executed Suite | Result |
| :--- | :--- | :--- | :--- |
| **Core `.venv`** (`Python 3.11.9`) | `numpy==1.26.4`, `pandas==2.2.3`, `scipy==1.14.1` (`0` ML packages installed) | `.\.venv\Scripts\python.exe -m pytest tests/` | **130 passed in 2.01s** (`0` failed, `0` skipped) |
| **Disposable ML Env** (`%TEMP%\stockpile-ml-venv`, `Python 3.11.9`) | `scikit-learn==1.6.1`, `xgboost==2.1.3`, `joblib==1.6.0`, `numpy==1.26.4`, `pandas==2.2.3`, `scipy==1.14.1`, `pytest==8.3.4` | `& "$env:TEMP\stockpile-ml-venv\Scripts\python.exe" -m pytest ml\tests\test_trainer.py` | **8 passed in 10.05s** (`0` failed, `0` skipped) |

Core suite breakdown (`130` tests): [test_fundamental_engine.py](file:///d:/Projects/StockPile/tests/test_fundamental_engine.py) (`27`), [test_technical_engine.py](file:///d:/Projects/StockPile/tests/test_technical_engine.py) (`28`), [test_quant_and_scoring.py](file:///d:/Projects/StockPile/tests/test_quant_and_scoring.py) (`16`), [test_risk_and_validation.py](file:///d:/Projects/StockPile/tests/test_risk_and_validation.py) (`38`), [test_ml_features_and_splits.py](file:///d:/Projects/StockPile/tests/test_ml_features_and_splits.py) (`9`), [test_ingestion_and_db.py](file:///d:/Projects/StockPile/tests/test_ingestion_and_db.py) (`12`).

---

## 4. Modified & Added Stage 0.3 Files

- **Modified Source Modules:** [fundamental/engine.py](file:///d:/Projects/StockPile/backend/app/engines/fundamental/engine.py), [fundamental/__init__.py](file:///d:/Projects/StockPile/backend/app/engines/fundamental/__init__.py), [technical/engine.py](file:///d:/Projects/StockPile/backend/app/engines/technical/engine.py), [technical/scorer.py](file:///d:/Projects/StockPile/backend/app/engines/technical/scorer.py), [technical/__init__.py](file:///d:/Projects/StockPile/backend/app/engines/technical/__init__.py), [quant/factors.py](file:///d:/Projects/StockPile/backend/app/engines/quant/factors.py), [scoring/engine.py](file:///d:/Projects/StockPile/backend/app/engines/scoring/engine.py), [risk/engine.py](file:///d:/Projects/StockPile/backend/app/engines/risk/engine.py), [ml/features/feature_builder.py](file:///d:/Projects/StockPile/ml/features/feature_builder.py), [ml/training/trainer.py](file:///d:/Projects/StockPile/ml/training/trainer.py)
- **Modified / Added Tests:** [test_fundamental_engine.py](file:///d:/Projects/StockPile/tests/test_fundamental_engine.py), [test_technical_engine.py](file:///d:/Projects/StockPile/tests/test_technical_engine.py), [test_risk_and_validation.py](file:///d:/Projects/StockPile/tests/test_risk_and_validation.py), [test_quant_and_scoring.py](file:///d:/Projects/StockPile/tests/test_quant_and_scoring.py), [test_ml_features_and_splits.py](file:///d:/Projects/StockPile/tests/test_ml_features_and_splits.py), [ml/tests/test_trainer.py](file:///d:/Projects/StockPile/ml/tests/test_trainer.py)
- **Updated Documentation:** [FINANCIAL_METHODOLOGY.md](file:///d:/Projects/StockPile/docs/FINANCIAL_METHODOLOGY.md), [DECISIONS.md](file:///d:/Projects/StockPile/docs/DECISIONS.md) (`ADR-011`), [TODO.md](file:///d:/Projects/StockPile/docs/TODO.md), [PROJECT_STATE.md](file:///d:/Projects/StockPile/docs/PROJECT_STATE.md), and [PHASE0_STAGE_0_3_REPORT.md](file:///d:/Projects/StockPile/docs/PHASE0_STAGE_0_3_REPORT.md)

---

## 5. Deferred Scope (Stage 0.4+)

- **Stage 0.4 (Next — Awaiting Approval):** Canonical `AnalysisResult` (`ADR-008`) adapter/schema contract and [backend/app/api/analysis.py](file:///d:/Projects/StockPile/backend/app/api/analysis.py) integration (`stock_analyses` persistence).
- **Stage 0.5–0.7:** Paper trading DB persistence & risk revalidation (`PaperBroker`, `proposals.py`, `scanner_router`, `risk_router`, Docker packaging), frontend JWT auth & live API wiring (`tsc`, `eslint`, `next build`), and end-to-end clean-DB acceptance verification.
