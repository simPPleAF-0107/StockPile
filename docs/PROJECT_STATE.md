# StockPile — Project State

**Last Verified:** 2026-11-30  
**Branch / Head:** `main` @ `403dd87` (Phase 0 Stages 0.1–0.7 + Phase 1 Stages 1.1–1.3 Workstreams 1–6 & authorized `33c8a72e4933` migration applied on working tree)  
**Canonical DB Identity:** `stockpile_db` (`33c8a72e4933 (head)`) / `stockpile_test_db` (`33c8a72e4933 (head)`) / role `stockpile`  
**Operating Mode:** `PAPER` only (`INR 5,000` initial capital)

## 1. Current Phase

**Phase 1 Stage 1.3 Complete — Awaiting Stage 1.4 Authorization**

- **Phase 0 Complete (`Stages 0.1–0.7`):** End-to-end live Uvicorn + Next.js runtime proxy acceptance, Chromium UI verification, and independent QA `APPROVED` ([PHASE0_STAGE_0_7_REPORT.md](./PHASE0_STAGE_0_7_REPORT.md)).
- **Phase 1 Architecture Roadmap (`PHASE1_ROADMAP.md`):** Established 8-stage Quantitative Research & Intelligence blueprint (`Stages 1.1–1.8`).
- **Stages 1.1–1.2.1 (`ADR-015`, `ADR-016`):** Survivorship eligibility, GiST constituent intervals, SHA-256 provenance batches, causal corporate-action adjustment (`adjuster.py`), revision-lineage fundamentals, post-`15:30 IST` cutoff, and `/api/v1/data/*` endpoints ([PHASE1_STAGE_1_2_1_REPORT.md](./PHASE1_STAGE_1_2_1_REPORT.md)).
- **Stage 1.3 Complete (`ADR-017`, [PHASE1_STAGE_1_3_REPORT.md](./PHASE1_STAGE_1_3_REPORT.md)):**
  - **Workstream 3 ([PHASE1_STAGE_1_3_WORKSTREAM_3_REPORT.md](./PHASE1_STAGE_1_3_WORKSTREAM_3_REPORT.md)):** Deterministic next-open engine (`backend/app/backtesting/`), `india_delivery_configurable_v1` / `stage05_paper_v1` Decimal `CostSchedule`, causal circuit/`ADV_20`/slippage gates, `T+1` settlement, FIFO lots, pre-split dividend receivables, fail-closed `RIGHTS`/`MERGER`/unresolved delistings, `INR 5,000` `RiskEngine` integration, observed-session calendar, and `BacktestMetrics` reconciliation (`qa-security-engineer`: **GO / APPROVED**).
  - **Workstream 4 & Authorized `stockpile_db` Migration ([PHASE1_STAGE_1_3_WORKSTREAM_4_REPORT.md](./PHASE1_STAGE_1_3_WORKSTREAM_4_REPORT.md), [PHASE1_STAGE_1_3_MIGRATION_REVIEW.md](./PHASE1_STAGE_1_3_MIGRATION_REVIEW.md)):** Persistent `BacktestStatus`, `BacktestRun`, `BacktestTrade`, `BacktestEquityPoint` ORM models (`33c8a72e4933`), `BacktestService`, IDOR/idempotency-enforced `/api/v1/backtests/*` endpoints, `OPEN_AT_END` `entry_quantity` display fix, daily `positions` snapshots (`qa-security-engineer`: **GO / APPROVED**; migration review: **GO**). Following `pg_dump -F c` backup verification (`264` TOC entries via `pg_restore -l`) and zero-row confirmation, `stockpile_db` upgraded cleanly `58e28da1e0db -> 33c8a72e4933 (head)`.
  - **Workstream 5 ([PHASE1_STAGE_1_3_WORKSTREAM_5_REPORT.md](./PHASE1_STAGE_1_3_WORKSTREAM_5_REPORT.md)):** Full cross-layer live Uvicorn + PostgreSQL E2E verification (`tests/test_stage13_e2e_integration.py`) on `stockpile_test_db` with zero runtime defects uncovered (`qa-security-engineer`: **GO / APPROVED**, `0 CRITICAL`, `0 HIGH`, `0 MEDIUM`, `2 LOW`, `2 INFO`).
  - **Workstream 6 (Documentation Closure):** Consolidated Stage 1.3 report and closure updates to `PROJECT_STATE.md`, `DECISIONS.md` (`ADR-017`), and `TODO.md` with zero code, test, config, or DB modifications.

## 2. Implemented & Verified Modules

| Module | Path | Verified Status |
| :--- | :--- | :--- |
| Config & Guardrails | `backend/app/config.py` | Complete (`LIVE` blocked; `analysis_allow_provider_fallback=False`; `PRODUCTION` blocks external feeds) |
| Database ORM & Alembic Setup | `backend/app/database/models/*.py`, `backend/migrations/` | **`29` domain tables + `10` PostgreSQL enum types** (`stockpile_db` and `stockpile_test_db` both at `33c8a72e4933 (head)`, `alembic check` clean, `0` rows) |
| Ingestion, Providers, Normalization & Validation | `backend/app/data/{providers,ingestion,normalization,validation}/` | Stages 1.1–1.2.1 verified (survivorship eligibility, GiST constituent intervals, `OHLCVValidator`/`FundamentalValidator`, offline `SyntheticResearchProvider` & `LocalCSVDataProvider`, SHA-256 batches, `adjust_ohlcv_as_of`, cash dividends, PIT `MarketCapHistory`, `Fundamental` revisions) |
| Security & Calendar | `backend/app/core/` | **Argon2id** (`bcrypt` legacy check + login rehash), `HS256` JWT + `HttpOnly` refresh cookies, NSE 2024–2027 calendar |
| Fundamental & Scoring Engines | `backend/app/engines/{fundamental,scoring}/` | Stage 0.3 verified (`27` fundamental + `7` composite tests passing) |
| Technical & Quant Engines | `backend/app/engines/{technical,quant}/` | Stage 0.3 verified (`28` technical + `9` quant tests passing) |
| Risk Engine & Portfolio Manager | `backend/app/engines/risk/engine.py`, `backend/app/portfolio/manager.py` | Stage 0.3 (`38` tests) + Stage 0.5 Decimal broker + Stage 1.3 reconciled `BacktestMetrics` |
| Chronological Backtesting Engine | `backend/app/backtesting/*.py` | Stage 1.3 Workstreams 3–5 verified (`34` unit/causality/CA/FIFO/DB tests passing; `qa-security-engineer` `APPROVED`) |
| Backtest Persistence, Service & API | `backend/app/services/backtest_service.py`, `backend/app/api/backtests.py`, `schemas.py` | Stage 1.3 Workstreams 4–5 verified (ownership/IDOR, Decimal JSON strings, idempotency, `[0, 100]` risk params, `5` persistence/constraint/replay/rollback tests) |
| Canonical Contract, Auth & Analysis APIs | `backend/app/engines/contracts.py`, `backend/app/services/analysis_service.py`, `backend/app/api/{auth,analysis,market}.py` | Stages 0.4–0.6 + Stage 1.2.1 PIT fundamental & quant-universe warning propagation verified |
| Paper Trading, Portfolio, Scanner & Risk APIs | `backend/app/services/paper_trading_service.py`, `backend/app/api/{proposals,portfolio,endpoints,schemas}.py` | Stages 0.5–0.6 verified (`FOR UPDATE` locking, idempotency, Decimal P&L, risk gates, DB scanner/risk) |
| Next.js Frontend UI & Client | `frontend/{app,components,lib,services,types,tests}/` | Stages 0.6–0.7 verified (`tsc --noEmit`, ESLint clean, `8/8` tests, `next build` `12/12`, untouched in Phase 1) |
| ML Feature & Training Pipeline | `ml/features/feature_builder.py`, `ml/training/trainer.py` | Stage 0.3 verified (`9` feature/split tests in `.venv` + `8` trainer tests in disposable ML venv) |
| Live Multi-Process Acceptance Suites | `tests/test_stage07_e2e_acceptance.py`, `tests/test_stage13_e2e_integration.py` | Stage 0.7 (`uvicorn` + `next start`, `2` tests) + Stage 1.3 WS5 (`uvicorn` + Stage 1.1/1.2 ingestion + PostgreSQL E2E reconciliation/replay/IDOR/`PAPER`, `2` tests) verified |

## 3. Last Executed Verification

- **Backend Full Test Suite (`.venv`, Python `3.11.9`):** `.\.venv\Scripts\python.exe -m pytest tests\ -q` — **`214 passed in 45.68s`** (`0` failed, `0` skipped; independent QA re-run: **`214 passed in 45.42s`**), including **`41 passed`** (`22.36s` primary / `23.30s` QA) across Stage 1.3 suites ([test_stage13_e2e_integration.py](../tests/test_stage13_e2e_integration.py): `2`, [test_stage13_backtest_api.py](../tests/test_stage13_backtest_api.py): `5`, [test_stage13_backtesting.py](../tests/test_stage13_backtesting.py): `34`), `14` Stage 1.2/1.2.1 tests, `12` Stage 1.1 tests, `2` Stage 0.7 tests, `3` Stage 0.6 tests, `6` Stage 0.5 tests, `6` Stage 0.4 tests, and `130` Stage 0.2–0.3 domain tests.
- **Static Checks (Post-Final Code/Test Edit):**
  - `.\.venv\Scripts\python.exe -m compileall -q backend ml tests` -> exit `0` (primary & QA).
  - `.\.venv\Scripts\ruff.exe check <14 Stage 1.3 created/modified files/dirs>` -> `All checks passed!` (exit `0`, primary & QA). *(Repo-wide `ruff check backend tests` outside Stage 1.3 retains `64` pre-existing Phase 0 lint items; the full repository is not lint-clean.)*
  - `.\.venv\Scripts\mypy.exe --explicit-package-bases backend\app` -> `Success: no issues found in 89 source files` (exit `0`, primary & QA).
- **PostgreSQL 18.6 & Alembic (Last Verified Check):**
  - `stockpile_db` *(migration authorized separately from test-DB round-trips)*: upgraded cleanly `58e28da1e0db -> 33c8a72e4933 (head)` after verified `pg_dump -F c` backup (`264` TOC entries via `pg_restore -l`) and zero-row confirmation; `alembic check`: `No new upgrade operations detected.`, `29` domain tables, `10` enums, `0` rows (`non_empty=[]`).
  - `stockpile_test_db`: `33c8a72e4933 (head)` (upgrade/downgrade/upgrade round-trip verified in Workstream 4; read-write E2E target in Workstream 5), `alembic check`: `No new upgrade operations detected.`, `29` domain tables, `10` enums, `0` leaked rows (`non_empty=[]`).
  - Untouched sibling databases: `stockpile` (`8,279,743` bytes, `0` tables) and `munchly` (`10,147,519` bytes, `35` tables).
- **Independent QA Verdict (Workstream 5):** **`GO / APPROVED`** (`qa-security-engineer`, `0 CRITICAL`, `0 HIGH`, `0 MEDIUM`, `2 LOW`, `2 INFO`).
- **Frontend & ML (Unchanged in Stage 1.3):** Stage 0.7 frontend (`tsc`, ESLint, `8` Vitest, `next build` `12/12`) and Stage 0.3 ML trainer suite (`8` tests in disposable ML venv).

## 4. Remaining Known Bugs & Deferred Stage Work

1. **Stage 1.3 Non-Blocking QA & Migration Observations (Open / Tracked):**
   - `all_eligible` / `index_constituents` universes lack the explicit `<= 500` instrument bound enforced on `explicit_instruments`; `POST /api/v1/backtests/` runs `BacktestEngine` synchronously inside `asyncio.to_thread` within the HTTP request lifecycle.
   - Migration `33c8a72e4933` adds `13` `NOT NULL` columns without `server_default` plus `backtest_trades.charges SET NOT NULL` (requiring a backfill/archival plan for any populated legacy installation), `downgrade()` drops Stage 1.3 tables/columns and truncates `charges` precision to `Numeric(12, 4)`, and `backtest_equity_points` retains redundant `ix_backtest_equity_points_run_date` alongside `uq_backtest_equity_points_run_date`.
   - Workstream 5 QA `[LOW]` / `[INFO]` items remain visible: `cleanup_ws5_fixture` fixed keys assume sequential pytest execution (`pytest -n` not established safe); `PaperTradingService` & live `/api/v1/analysis/*` fallback tests remain in existing suites rather than repeated inside `test_stage13_e2e_integration.py`; fundamental PIT `15:30 IST` cutoff assertions remain in `test_stage13_backtesting.py`; and `alembic` invoked with `cwd=backend` requires `ALEMBIC_DATABASE_URL` or repo-root `alembic -c backend/alembic.ini`.
2. **Data Provenance, Cost Assumptions & Compliance Disclaimers:** No production market-data provider has been approved or integrated; synthetic/`local_unverified` datasets and default `india_delivery_configurable_v1` rates (`is_verified_exchange_tariff=False`) do not establish real market performance or production profitability.
3. **Host Debt & Deferred Scope:** `64` pre-existing Phase 0 Ruff findings outside Stage 1.3 files; `docker` CLI/daemon unavailable on host; Stages `1.4–1.8` (`ml_score = None`) and `P3` production/licensing/regulatory hardening remain deferred.

## 5. Exact Next Task

1. Review Stage 1.3 closure docs ([PHASE1_STAGE_1_3_REPORT.md](./PHASE1_STAGE_1_3_REPORT.md), [PROJECT_STATE.md](./PROJECT_STATE.md), [DECISIONS.md](./DECISIONS.md), [TODO.md](./TODO.md)).
2. **Stage 1.4 — Multi-Stock Quantitative Factor Research & Statistical Validation:** **Awaiting Authorization** *(not started)*.
