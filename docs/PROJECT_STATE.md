# StockPile — Project State

**Last Verified:** 2026-12-03  
**Branch / Scope:** `main` (Phase 0 Stages 0.1–0.7 + Phase 1 Stages 1.1–1.3 + Stage 1.4 Workstreams 1–3 + Recommendation 2A research & Strategy C closure memo)  
**Canonical DB Identity:** `stockpile_db` (`33c8a72e4933 (head)`) / `stockpile_test_db` (`33c8a72e4933 (head)`) / role `stockpile`  
**Operating Mode:** `PAPER` only (`INR 5,000` initial capital)  
**Epistemic Cap:** **`L1_TECHNICAL` ONLY** (`0` real historical market rows; synthetic fixtures validate math, PIT, and accounting only)

## 1. Current Phase

**Phase 1 Stage 1.4 WS1–WS3 Complete & Accepted; Recommendation 2A Complete — Stage 1.4 WS4 & 2B Remain NOT Authorized**

- **Phase 0 Complete (`Stages 0.1–0.7`):** End-to-end live Uvicorn + Next.js runtime proxy acceptance, Chromium UI verification, and independent QA `APPROVED` ([PHASE0_STAGE_0_7_REPORT.md](./PHASE0_STAGE_0_7_REPORT.md)).
- **Phase 1 Architecture Roadmap (`PHASE1_ROADMAP.md`):** Established 8-stage Quantitative Research & Intelligence blueprint (`Stages 1.1–1.8`).
- **Stages 1.1–1.2.1 (`ADR-015`, `ADR-016`):** Survivorship eligibility, GiST constituent intervals, SHA-256 provenance batches, causal corporate-action adjustment (`adjuster.py`), revision-lineage fundamentals, post-`15:30 IST` cutoff, and `/api/v1/data/*` endpoints ([PHASE1_STAGE_1_2_1_REPORT.md](./PHASE1_STAGE_1_2_1_REPORT.md)).
- **Stage 1.3 Complete (`ADR-017`, [PHASE1_STAGE_1_3_REPORT.md](./PHASE1_STAGE_1_3_REPORT.md)):** Chronological next-open `BacktestEngine`, `CostSchedule` (`india_delivery_configurable_v1` / `stage05_paper_v1`, `is_verified_exchange_tariff=False`), `T+1` settlement, FIFO lots, pre-split dividend receivables, fail-closed `RIGHTS`/`MERGER`/unresolved delistings, `RiskEngine` integration, persistence (`33c8a72e4933`), `/api/v1/backtests/*`, and live Uvicorn + PostgreSQL E2E verification (`qa-security-engineer`: **GO / APPROVED**).
- **Stage 1.4 Complete through WS3 (`L1_TECHNICAL` Only):**
  - **WS1 ([PHASE1_STAGE_1_4_WORKSTREAM_1_REPORT.md](./PHASE1_STAGE_1_4_WORKSTREAM_1_REPORT.md)):** Master research methodology, statistical inference, data feasibility, and PostgreSQL registry schema blueprint (owner decisions ratified).
  - **WS2 ([PHASE1_STAGE_1_4_WORKSTREAM_2_REPORT.md](./PHASE1_STAGE_1_4_WORKSTREAM_2_REPORT.md)):** Hardened ingestion (`batches.py`, `fundamental_loader.py` INR checks & secret scrubbing), bounded `load_research_dataset_bundle_from_db`, `FACTOR_REGISTRY` (`21` static `22`-field `FactorSpec`s, `5` Tier-A primaries), 7-code missingness precedence, `_CausalCleanSliceCache`, SEBI LODR single-track PIT TTM, dual forward-return/delisting-stress engine, `20`-field `PITPanel`, and `N=36, T=1,008` L1 synthetic fixture (completed & owner-accepted; dual Quant + QA `GO`).
  - **WS3 ([PHASE1_STAGE_1_4_WORKSTREAM_3_REPORT.md](./PHASE1_STAGE_1_4_WORKSTREAM_3_REPORT.md)):** Remediated all 5 Low + 3 Info WS2 items; pure-NumPy PSD `1/T` Bartlett HAC (`stats.py`), 4-scenario Monte Carlo Type-I calibration, non-overlapping IC/ICIR, JT `K`-tranches, Holm-Bonferroni / BY + `TrialCounterLedger`, periodic DSR; causal regime-dummy HAC OLS (`regimes.py`); Track A/B purged/embargoed `HoldoutLockRegistry` (`splits.py`); `FactorQuintileStrategy` + dual `L3a`/`EqualWeight`/`L3b` adapter (`backtest_adapter.py`, `strategies.py`); unified `_load_dataset_core` `<= 500` instrument bound (`data_loader.py`); and `_CausalBacktestAdjustmentCache` (`5.77x` per-call speedup, bit-identical Stage 1.3 output) (completed & owner-accepted; dual `quant-researcher` + `qa-security-engineer` `GO`).
  - **WS4 (Research Persistence & `/api/v1/research/*` API):** **NOT authorized.**
- **Recommendation 2A Complete (Research & Planning Only):**
  - Published [PHASE1_RECOMMENDATION_2A_VENDOR_RESEARCH.md](./PHASE1_RECOMMENDATION_2A_VENDOR_RESEARCH.md), [PHASE1_RECOMMENDATION_2A_CORRECTION_ADDENDUM.md](./PHASE1_RECOMMENDATION_2A_CORRECTION_ADDENDUM.md), and [PHASE1_RECOMMENDATION_2A_DEPLOYMENT_STRATEGY_MEMO.md](./PHASE1_RECOMMENDATION_2A_DEPLOYMENT_STRATEGY_MEMO.md). Retained role-based vendor shortlist (zero vendor selected) and adopted **Strategy C (Hybrid)** as the planning baseline.

## 2. Implemented & Verified Modules

| Module | Path | Verified Status |
| :--- | :--- | :--- |
| Config & Guardrails | `backend/app/config.py` | Complete (`LIVE` blocked; `analysis_allow_provider_fallback=False`; `PRODUCTION` blocks external feeds) |
| Database ORM & Alembic Setup | `backend/app/database/models/*.py`, `backend/migrations/` | **`30` total tables (`29` domain + `alembic_version`) + `10` PostgreSQL enums** (`stockpile_db` & `stockpile_test_db` both `33c8a72e4933 (head)`, `0` domain rows) |
| Ingestion, Providers, Normalization & Validation | `backend/app/data/{providers,ingestion,normalization,validation}/` | Stages 1.1–1.2.1 + WS2–WS3 hardened (`provenance_tier` consistency, scrubbed batch metadata, INR-only validation, `adjust_ohlcv_as_of`, PIT fundamentals) |
| Security & Calendar | `backend/app/core/` | **Argon2id** (`bcrypt` legacy check + login rehash), `HS256` JWT + `HttpOnly` refresh cookies (`jti`), NSE 2024–2027 calendar |
| Analytical, Risk & Scoring Engines | `backend/app/engines/` | Stage 0.3–0.4 verified (`FundamentalAnalyzer`, `TechnicalAnalyzer`, `MultiFactorModel`, `RiskEngine`, `CompositeScorer`, keyword `SentimentAnalyzer`; `prediction/` stub) |
| Quantitative Research Engine (`L1`) | `backend/app/research/` | Stage 1.4 WS2–WS3 verified (`specs`, `corporate_actions`, `fundamentals`, `forward_returns`, `factors`, `processor`, `panel`, `stats`, `regimes`, `splits`, `backtest_adapter`) |
| Chronological Backtesting Engine & API | `backend/app/backtesting/`, `backend/app/services/backtest_service.py`, `backend/app/api/backtests.py` | Stage 1.3 + WS3 `_CausalBacktestAdjustmentCache` + `FactorQuintileStrategy` + `_load_dataset_core` `<= 500` bound verified |
| Paper Trading, Portfolio, Scanner & Risk APIs | `backend/app/services/paper_trading_service.py`, `backend/app/api/{portfolio,proposals,endpoints,schemas}.py` | Stages 0.5–0.6 verified (`FOR UPDATE` locking, idempotency, Decimal P&L, risk gates, DB scanner/risk) |
| Next.js Frontend UI & Client | `frontend/{app,components,lib,services,types,tests}/` | Stages 0.6–0.7 verified (`7` routes; `tsc --noEmit` & `next lint` clean; missing UI for `/backtests`, `/watchlists`, `/data`) |
| ML Feature & Training Pipeline | `ml/features/feature_builder.py`, `ml/training/trainer.py` | Stage 0.3 diagnostic unit tests only (`ml/artifacts/` = `0` files; `ml_score = None`; 4 PIT/purge fixes logged for Stage 1.6) |

## 3. Last Executed Verification

- **Full Backend Pytest Baseline (recorded post-WS3 final edit in [PHASE1_STAGE_1_4_WORKSTREAM_3_REPORT.md](./PHASE1_STAGE_1_4_WORKSTREAM_3_REPORT.md)):** `.\.venv\Scripts\python.exe -m pytest tests/ -q` -> **`248 passed in 482.43s`** (`0` failed, `0` skipped — covering `41` Stage 1.3, `23` WS2 pytest items [`21` test functions], `11` WS3, and `173` prior tests). Dual independent audits (`quant-researcher` & `qa-security-engineer`) returned **`GO`**.
- **Read-Only Audit & Static Checks (Verified 2026-12-02):**
  - `.\.venv\Scripts\python.exe -m mypy --no-incremental --cache-dir="" --explicit-package-bases backend/app ml` -> **`Success: no issues found in 106 source files`** (`0` errors; 2 existing untyped-body notes in `registry.py:27-28`).
  - `.\.venv\Scripts\python.exe -m ruff check --no-cache --statistics backend ml tests` -> **`64` pre-existing Phase 0 lint items** (`41 F401`, `12 I001`, `10 UP007`, `1 UP017`); Stage 1.3–1.4 modules have `0` Ruff errors.
  - `frontend`: `npx tsc --noEmit` -> exit `0`; `npm run lint` (`next lint`) -> `✔ No ESLint warnings or errors`.
  - PostgreSQL `SET TRANSACTION READ ONLY` across `stockpile_db` & `stockpile_test_db` -> both at `33c8a72e4933`, `30` tables (`29` domain + `alembic_version`), `10` enums, `0` domain rows (`non_empty={}`); `data/` = `0` files; `ml/artifacts/` = `0` files.

## 4. Remaining Known Bugs, Risks & Unapproved Scope

1. **Data & Licensing Constraints:** Zero licensed NSE/BSE feeds ingested (`L2–L4` hard-blocked). Unresolved NSE Non-Display classification (`INR 23.90L` CM L1 + `INR 4.60L` Index `w.e.f. 2026-04-01` if EOD calculations trigger) and external display/derived-data rulings require written exchange confirmation before Recommendation 2B.
2. **Pre-Deployment Hardening & Query/UI Debt:** `config.py` lacks `PRODUCTION` validator rejecting default `secret_key`/`debug=True`; `main.py` hardcodes localhost CORS; `/auth/*` lacks rate limiting & JWT `jti` revocation; `POST /api/v1/backtests/` binds `AsyncSession`/thread-pool across HTTP lifecycle and lets `_load_dataset_core` `ValueError` surface as `500`; `portfolio_snapshots` has `0` writers; N+1 `MarketPrice` queries & full-table scanner scan; broken `docker-compose.yml` frontend command/volume; missing UI for `/backtests/*`, `/watchlists/*`, `/data/*` and duplicate concurrent calls in `stock-analysis/page.tsx`.
3. **Minor / Housekeeping:** `panel.py:277-284` `_CausalCleanSliceCache` non-blocking `n_cur == 0` metadata edge; `backtest_equity_points` duplicate `ix_backtest_equity_points_run_date`; `33c8a72e4933` downgrade precision/nullability note; `TechnicalSignal`/`PortfolioSnapshot` `float` annotations; `64` Phase 0 Ruff items; ESLint v9 flat config migration pending; `4` `feature_builder.py` PIT/purge items logged for Stage 1.6; `NSEDataProvider` stub `is_official_feed=True`; `"ArthNex AI"` legacy strings; `docker` CLI unavailable on host.

## 5. Exact Next Owner Decisions Required (No Implementation Authorized)

1. **Strategy C Planning Baseline (`Gate 1` Prep):** Decide whether to authorize sending written classification/quote packets to NSE Data & Analytics, BSE, NSE Indices, BSE Index Services, CMIE, CMOTS, Accord (`ACE Datafeed`), and FinEdge (`Recommendation 2B` remains blocked pending written evidence).
2. **Parallel Engineering Scoping:** Decide separately whether to authorize (a) frontend UI exposure of existing Stage 1.3 `/backtests/*`, `/watchlists/*`, `/data/*` & `/stock-analysis` call deduplication, and/or (b) targeted P0 pre-deployment security/runtime hardening.
3. **Stage 1.4 WS4 & Stages 1.5–1.8:** Remain **NOT authorized** pending explicit owner approval.
