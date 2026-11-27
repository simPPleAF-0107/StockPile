# StockPile — Phase 0 Stage 0.1 Baseline Audit & Env Prep Check

**Date:** 2026-11-27  
**Canonical Identity:** **StockPile** · Database `stockpile_db` · Role `stockpile`  
**Scope:** Stage 0.1 baseline audit + non-destructive environment setup check (no application code modified).

---

## 1. Verified Repository State

- **Git Branch & Head:** `main` @ `403dd87` (`feat: Complete ArthNex AI investment intelligence platform`; prior commit `9023b40`).
- **Working Tree Status (`git status --short`):** Tracked codebase (`103` files, `11,353` workspace lines across `75` `.py`, `9` `.tsx`, `1` `.ts` files) is **clean/unmodified**. Untracked setup/documentation items: `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.agents/`, `docs/`.
- **Secret Hygiene:** Tracked `.env*` files: `.env.example` only. No `.env` file exists in the workspace root.
- **Migration History:** [backend/migrations/versions/](../backend/migrations/versions/.gitkeep) contains only `.gitkeep` — no initial Alembic revision exists yet.

---

## 2. Environment Readiness

| Component | Baseline Status | Notes & Action Needed |
| :--- | :--- | :--- |
| **Python Interpreters** | `Python 3.13.3` on `PATH`; `Python 3.11.9` used for root `.venv/` | Root `.venv` created (`Python 3.11.9`), `pip` upgraded to `26.3`; `pip install -r backend/requirements.txt` **failed on `pandas-ta==0.3.14b1`** (`Requires-Python >=3.12` for `0.4.67b0+`, no `0.3.14b1` on PyPI; `pandas_ta` is not imported anywhere in repo). |
| **Backend Dependencies** (`backend/requirements.txt`) | **21 / 44 installed** globally on `3.13`; `.venv` awaiting dependency confirmation | Missing deps (`asyncpg`, `psycopg2-binary`, `alembic`, `python-jose`, `passlib`, `python-multipart`, `yfinance`, `ta`, `xgboost`, `lightgbm`, `shap`, `optuna`, `pyportfolioopt`, `cvxpy`, `torch`, `apscheduler`, `structlog`, `pytest-asyncio`, `pytest-cov`, `factory-boy`, `ruff`, `mypy`) not yet installed into `.venv` due to `pandas-ta` abort. |
| **Linting & Type Tools** | `ruff` missing, `mypy` missing | Blocked behind `.venv` `requirements.txt` resolution. |
| **Node.js & Frontend** | Node `v22.13.1`, npm `10.9.2`; `npm install` completed (`439` packages in `59s`) | `frontend/package-lock.json` created; `tsc --noEmit` **exited 2** (`app/market-scanner/page.tsx(123-124)` cast error); `npm run lint` **exited 1** (ESLint not initialized); `frontend/public` is empty/untracked. |
| **PostgreSQL** | Windows service `postgresql-x64-18` (`psql 18.6`) **Running** on `localhost:5432` | `psql -w -U postgres` failed with `fe_sendauth: no password supplied`; `%APPDATA%\postgresql\pgpass.conf` absent; existing roles/`stockpile_db` not yet inspectable without credentials. |
| **Docker & Redis** | `docker` not installed / not on `PATH`; `redis-server` not found | Local PostgreSQL 18 backs Stage 0.2–0.7 validation; Redis features are not currently wired in code. |

---

## 3. Existing Test & Compilation Results

- **Python Compilation (`py_compile` across 75 `.py` files):** **0 syntax errors**.
- **Existing Pytest Suite (`python -m pytest tests/ -v --tb=short`):**
  - **`73 passed, 1 warning in 1.39s`** across:
    - `tests/test_technical_engine.py` (21 tests)
    - `tests/test_fundamental_engine.py` (19 tests)
    - `tests/test_risk_and_validation.py` (33 tests)
  - Warning: `Unknown config option: asyncio_mode` (because `pytest-asyncio` is not installed).
  - **Coverage Gaps:** Zero tests currently cover `backend/app/api/*`, `backend/app/database/models/*`, `backend/app/data/ingestion/*`, `backend/app/engines/risk/engine.py`, `backend/app/engines/scoring/engine.py`, `backend/app/engines/quant/factors.py`, `backend/app/engines/sentiment/engine.py`, or `ml/*`.
- **Frontend Checks (`tsc`, `lint`):** `tsc --noEmit` failed with 2 errors in `frontend/app/market-scanner/page.tsx` lines 123–124 (`Conversion of type 'ScanResult' to type 'Record<string, unknown>'`); `npm run lint` failed (exit `1`, no `.eslintrc` configured). `next build` not run yet.

---

## 4. Confirmed Issues & Reproduction Evidence

Every item below was independently reproduced or verified directly in the current files:

### P0 — Database / Ingestion & Financial Correctness Bugs
1. **ORM vs. Ingestion Loaders Mismatches**
   - `instrument_loader.py` constructs `ExchangeListing(..., series=...)` (column absent in `ExchangeListing`), uses `MarketCapCategory.*_CAP` (`LARGE`/`MID`/`SMALL`/`MICRO` in ORM), and generates fallback `INE-{symbol}` / `NSE-{symbol}` strings that exceed `Instrument.isin` (`String(12)`).
   - `price_loader.py` accesses `MarketPrice.trade_date` (ORM column is `trading_date`) and writes `DailyReturn(trade_date=..., daily_return=..., log_return=...)` (ORM columns are `date`, `return_1d`, `return_5d`, `return_20d`, `return_60d`).
   - `index_loader.py` writes `MarketIndex(index_name=..., trade_date=..., source=...)` (ORM columns are `name`, `date`, no `source`).
2. **Analysis API vs. Engine Contract Mismatch ([backend/app/api/analysis.py](../backend/app/api/analysis.py))**
   - Verified `TechnicalAnalyzer` exposes only `['analyze']` (`hasattr(ta, 'compute_all_indicators') == False`, `hasattr(ta, 'generate_report') == False`).
   - Verified `FundamentalAnalyzer().analyze({'roe': 20.0})` raises **`KeyError: 0`** because it expects `list[dict]`; `analysis.py` also accesses nonexistent `.growth_score` and `.piotroski_f_score` attributes.
   - Verified `analysis.py` passes dict `evidence` items while [frontend/app/stock-analysis/page.tsx](../frontend/app/stock-analysis/page.tsx) expects `string[]`.
3. **`FundamentalAnalyzer` UnboundLocalError ([backend/app/engines/fundamental/engine.py](../backend/app/engines/fundamental/engine.py#L266-L276))**
   - **Reproduced:** `FundamentalAnalyzer().analyze([{'eps': 20}, {'eps': 15}, {'eps': 10}], symbol='TEST')` raised `UnboundLocalError: cannot access local variable 'years' where it is not associated with a value`.
4. **Piotroski & Financial Integrity Investigation Items**
   - **Verified:** `piotroski_f_score({}, {})` returns **`1`** (unconditionally adds `+1` assuming no dilution at line 84) and substitutes `roe` for ROA, `operating_margin` for gross margin, and `revenue` growth for asset turnover.
   - **Verified:** `PaperBroker` sets `IndianTradingCosts(flat_brokerage=0)` while default `IndianTradingCosts()` sets `flat_brokerage=20.0` (`max(20.0, pct)`), charges delivery STT (`0.1%`) on sell only (`compute_buy` sets `stt=0`), and `Trade` ORM lacks `sebi_fee`.
5. **Risk Engine Bugs ([backend/app/engines/risk/engine.py](../backend/app/engines/risk/engine.py))**
   - **Reproduced Weight Misalignment:** On `[1% zero-vol asset, 99% high-vol asset]`, `compute_portfolio_risk` returned annualized volatility **`0.008`** instead of `~0.79` because `weights.sort(reverse=True)` runs before `returns_df * port_weights`.
   - **Reproduced Empty Holdings & Zero-ADV:** `compute_portfolio_risk([])` returns `portfolio_value=0.0, cash=0.0`; `validate_trade(..., avg_daily_volume=0)` returns **`passed=True`**.
6. **ML Training Pipeline Leakage & Small-Dataset Failure ([ml/training/trainer.py](../ml/training/trainer.py))**
   - **Reproduced Crash:** `ModelTrainer.train_random_forest(tr, te)` on 400 rows raised `ValueError: Found array with 0 sample(s)` because 252d `momentum_12_1` leaves 0 non-NaN rows in `train_df`.
   - **Verified Leakage:** Lines 109–112 & 169–172 calibrate `CalibratedClassifierCV(..., cv="prefit")` directly on `X_test, y_test` and evaluate metrics on that same test split.

### P1 — Engine Edge Cases, Persistence, Docker & Frontend Gaps
7. **Supertrend & Quant Bugs:**
   - **Reproduced:** `supertrend(c+2, c-2, c, period=10)` on strictly falling series (`150 -> 100`) returned `[1, -1, -1]` at indices `10:13` (inverted initial direction at `i == period`).
   - Verified `TechnicalScorer` references keys (`bollinger_bandwidth`, `bollinger_pctb`, `pct_from_52w_high`, `pct_from_52w_low`) not returned by `TechnicalAnalyzer`.
   - Verified `MomentumStrategy.cross_sectional_momentum` expects cumulative price/wealth ratios despite parameter name `returns_df`.
8. **Decision Enum Mismatch:** `CompositeScorer` emits `'STRONG_BUY'` and `'INSUFFICIENT_EVIDENCE'`; ORM `Decision` enum only allows `['BUY', 'SELL', 'HOLD', 'WATCH', 'AVOID']`.
9. **Missing Paper Execution Persistence:** `PaperBroker` operates purely in-memory; `POST /api/v1/proposals/{id}/approve` marks `APPROVED` without `RiskEngine` revalidation or persisting `PaperOrder`, `Trade`, `Holding`, or updated `Portfolio.cash_balance`.
10. **Docker & Packaging:** `docker-compose.yml` mounts `./backend:/app` and runs `uvicorn app.main:app`, incompatible with `backend.app.*` imports; `frontend/public` is empty/untracked; `README.md` uses `postgres` instead of `db`.
11. **Frontend Wiring:** No Login/Register UI or JWT handling; `market-scanner/page.tsx` calls `GET /api/v1/scanner` (`items`) instead of `POST /api/v1/scanner/run` (`results`); `portfolio/`, `risk-centre/`, and `approvals/` display static hardcoded initial states.

---

## 5. Prioritised Phase 0 Implementation Plan

1. **Pre-Stage 0.2 (Pending Approvals):** Resolve unused `pandas-ta==0.3.14b1` in `backend/requirements.txt` and finish installing `.venv` (`Python 3.11.9`); inspect/provision `stockpile` role + `stockpile_db` (+ disposable `stockpile_test_db`) on PostgreSQL 18 using local `.env` credentials.
2. **Stage 0.2:** Fix `instrument_loader.py`, `price_loader.py`, `index_loader.py`, `Decision` enum; generate & test initial Alembic migration (`upgrade head` + `downgrade`) on clean disposable DB; add deterministic ingestion/validation tests.
3. **Stage 0.3:** Introduce canonical `AnalysisResult` & `EvidenceItem` contracts (ADR-008); fix `FundamentalAnalyzer` `years` & Piotroski transparency warnings; fix `supertrend()`, `cross_sectional_momentum`, `TechnicalScorer`, and `backend/app/api/analysis.py`.
4. **Stage 0.4:** Fix `RiskEngine` weight alignment, empty-holdings cash, zero-ADV gate; fix `ModelTrainer` validation-split calibration & empty-row handling; add deterministic known-answer financial & anti-leakage tests.
5. **Stage 0.5:** Fix Docker/PYTHONPATH assumptions; wire `PaperBroker` + `RiskEngine` revalidation + DB `PaperOrder`/`Trade`/`Holding`/`AuditLog` transactions on proposal approval; implement DB-backed scanner & risk endpoints.
6. **Stage 0.6:** Implement frontend auth/JWT flow, connect Scanner/Analysis/Portfolio/Risk/Approvals to live APIs, and pass `tsc --noEmit`, `npm run lint`, and `npm run build`.
7. **Stage 0.7:** Full clean-DB-to-UI acceptance run + produce `docs/PHASE0_ACCEPTANCE_REPORT.md`.

---

## 6. Stage 0.1 Exit Assessment

- **Stage 0.1 Audit Deliverable Complete:** Repository state, environment readiness, baseline tests (`73/73` passing), and confirmed bugs (with reproductions) are verified and recorded here with **zero edits to application code**.
- **Environment Blockers Before Stage 0.2:** (1) `pandas-ta==0.3.14b1` blocks `pip install -r backend/requirements.txt` in Python `3.11.9` `.venv` (package unused in code); (2) PostgreSQL 18 requires user-supplied password/confirmation to inspect existing roles/databases and create role `stockpile` + database `stockpile_db`.
- **Status:** **PAUSED FOR USER CONFIRMATION** on `backend/requirements.txt` (`pandas-ta`) and PostgreSQL credentials/provisioning before running **Stage 0.2 (Database & Ingestion Integrity)**.
