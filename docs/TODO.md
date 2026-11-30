# StockPile — Backlog & Task Queue

**Execution Policy:** Phase 0 (Stages 0.1–0.7) and Phase 1 Stages 1.1–1.3 are complete. New implementation work remains gated behind explicit stage authorization before modifying application code or database schemas. Local PostgreSQL identity: database `stockpile_db`, role `stockpile`.

**Stage Roadmap:**
- **Phase 0 (`Stages 0.1–0.7`, Complete):** Baseline audit (`0.1`), database/ingestion integrity (`0.2`, `52711de87331`), financial/risk/ML correctness (`0.3`), canonical `AnalysisResult` (`0.4`), paper-trading persistence (`0.5`, `2503e1eb9769`), frontend auth/UI (`0.6`), and live E2E acceptance (`0.7`)
- **Phase 1 — Stage 1.1 (Complete):** Survivorship-free universe & historical market data (`4adebb6a26ed`)
- **Phase 1 — Stage 1.2 & 1.2.1 (Complete):** Corporate actions, PIT fundamentals (`58e28da1e0db`), and defensive hardening
- **Phase 1 — Stage 1.3 (Complete):** Chronological backtesting engine, persistence (`33c8a72e4933`), API, and live E2E verification
- **Next Authorized Stage (`Phase 1`):** **Stage 1.4 — Multi-Stock Quantitative Factor Research** (**Awaiting Authorization**; `Stages 1.5–1.8` future Phase 1 roadmap, `P3` production/licensing/broker readiness later)

---

## Phase 0 — Critical Verified Bugs (Strict Execution Order)

### 1. Financial Correctness Bugs (Stage 0.3 — Complete)
- [x] **Fix `FundamentalAnalyzer.analyze()`, `piotroski_f_score`, & `altman_z_score`:** Eliminated `years` `UnboundLocalError`, added `piotroski_f_score_detailed` distinguishing `0/9` from missing criteria without unconditional `+1` or `or 0` upgrades, disclosed accounting proxies explicitly, excluded Financial Services and `0.5 * TA` fabrication from Altman Z'', removed neutral-50 empty-data inflation, added peer-relative valuation scoring, and fixed `14` vs `15` coverage count skew.
- [x] **Fix `RiskEngine.compute_portfolio_risk()` & hard risk gates:** Aligned weights strictly by `instrument_id`, added explicit `cash_balance` with empty-holdings preservation and documented `0%` assumed cash yield, verified volatility/VaR/CVaR/Sharpe/LPM2 Sortino/drawdown/beta against known-answer fixtures, fixed `__init__` `0.0` falsy-`or` bug, and made Gate 8 `avg_daily_volume` (`None`/`<= 0`/`< 10,000`) and Gate 3 `stop_loss` fail-closed.
- [x] **Fix `supertrend()`, `TechnicalScorer`, `MultiFactorModel`, & `CompositeScorer`:** Implemented clamped final Supertrend bands with `NaN` warmup and `prev_dir` transitions, fixed RSI `50/100` boundary handling, `<200`-bar trend/evidence consistency, causal Ichimoku, date-aligned relative strength, reconciled `TechnicalScorer` keys and directional volume confirmation, replaced `.fillna(0.5)` factor imputation with minimum-coverage renormalization, fixed compounded `12-1` momentum and `MomentumStrategy` inputs, and enforced finite bounds, multi-veto collection, and minimum `>= 0.50` effective weight (`>= 2` engines) in `CompositeScorer`.

### 2. ML Leakage & Training-Data Issues (Stage 0.3 — Complete)
- [x] **Fix ML calibration leakage, purged splits, & small-dataset gates (`ml/`):** Moved `CalibratedClassifierCV` (`FrozenEstimator` + `PrefitClassifierAdapter`) and XGBoost `eval_set` strictly onto `val_df`, added purged `chronological_split` and 3-way `walk_forward_train_val_test_splits`, fixed `TargetBuilder` `next_open`/interior-`NaN` handling, added point-in-time `published_at` fundamental alignment and causal regime series, excluded `<50%`-coverage features strictly via `train_df`, added diagnostic (`60/30/30`) vs production (`504/126/126`) gates, and updated UTC/`stockpile_` naming.

### 3. Data Ingestion & ORM Contracts (Stage 0.2 — Complete)
- [x] **Align ingestion loaders with ORM schemas:** Fixed `instrument_loader.py`, `price_loader.py`, `index_loader.py`, and `OHLCVValidator`.
- [x] **Align `Decision`, `Trade`, `MarketIndex` & `ExchangeListing` ORM schemas:** Added `STRONG_BUY` & `INSUFFICIENT_EVIDENCE` to `Decision`, `source`/`retrieved_at` to `MarketIndex`, `sebi_fee` to `Trade`, and `unique=True` on `ix_exchange_symbol`.

### 4. Canonical `AnalysisResult` Contract & API Integration (Stage 0.4 — Complete)
- [x] **Establish canonical `AnalysisResult` Pydantic model (`ADR-008`):** Created `backend/app/engines/contracts.py` adapting `TechnicalResult`, `FundamentalResult`, `AggregateSentiment`, `FactorScores`/`MarketRegime`, `RiskCheckResult`/`PortfolioRiskReport`, and `CompositeDecision` onto one strictly validated shared contract (`symbol, component, score, signals, evidence, warnings, data_timestamp, data_coverage, confidence, methodology_version, insufficient_evidence, missing_fields, decision, provenance, metrics`).
- [x] **Fix `backend/app/api/analysis.py` & `AnalysisService`:** Added `backend/app/services/analysis_service.py` and rewrote `/api/v1/analysis/{symbol}`, `/latest`, `/technical`, and `/fundamental` to use Stage 0.3 engine interfaces, DB-first loading with `asyncio.to_thread` provider fallback, `IndianMarketCalendar` trading-session staleness checks, atomic PostgreSQL `stock_analyses` upsert/retrieval, sanitized error handling, and `6` API/DB integration tests (`136` total core tests passing).

### 5. Paper Trading Persistence, Risk Revalidation & Backend Integration (Stage 0.5 — Complete)
- [x] **Restructure, verify & install `.venv` dependencies (Stage 0.1/0.2)**
- [x] **Verify `.env` PostgreSQL connectivity & initial Alembic migration (`52711de87331`) (Stage 0.2)**
- [x] **Provider boundary, schema `2503e1eb9769`, transactional `PaperTradingService` & DB-backed APIs:** Defaulted `analysis_allow_provider_fallback=False` and blocked `PRODUCTION`/disabled external calls across `/analysis/*` and `/market/*`; applied `2503e1eb9769 (head)` (`Numeric(14, 6)` statutory charges, `realized_pnl`, `cost_basis`, unique/idempotency indexes, 5 `CHECK` constraints); added `ROUND_HALF_UP` Decimal broker math, `FOR UPDATE` locking, `Idempotency-Key`, live DB/ADV/IST/INR risk revalidation, and commit-before-HTTP audits in `PaperTradingService`; wired DB valuation/orders/trades (`portfolio.py`), DB scanner & portfolio risk endpoints (`endpoints.py`), Docker runtime configs, and `tests/test_paper_trading_and_stage05.py` (`142` tests passing, QA `APPROVED`).

### 6. Frontend Authentication & API Wiring (Stage 0.6 — Complete)
- [x] **Authentication & Argon2id session lifecycle:** Migrated backend password hashing to `argon2-cffi==23.1.0` (`Argon2id`) with legacy `bcrypt` verification and login rehash; added `HttpOnly` refresh cookies, `/auth/logout`, `/login`/`/register`, `AuthContext` + `AppShell` route protection, memory-only `accessToken`, single-flight refresh, and `sanitizeNextPath` (zero `localStorage`/`sessionStorage` secrets).
- [x] **Typed API client & all DB-backed screens:** Fixed scanner `TS2352` errors and wired Overview, DB-search-assisted Stock Analysis (`PriceChart`, structured `evidence`, missing-vs-`0/9` Piotroski, `ml_score = None`, `INSUFFICIENT_EVIDENCE`, invalidation triggers, proposal creation), Market Scanner, Portfolio (6-decimal fees, nullable MTM), Approvals, Risk Centre (100x drawdown scaling, 4-key concentration metrics, stress tests), Research Assistant, ESLint, `tsc`, `npm test` (`7/7`), and `next build` (`12/12`), with `145` backend tests passing and QA `APPROVED`.

### 7. End-to-End Acceptance & System Validation (Stage 0.7 — Complete)
- [x] **Full clean-DB-to-UI acceptance run & produce [PHASE0_STAGE_0_7_REPORT.md](./PHASE0_STAGE_0_7_REPORT.md):**
  - Verified empty-to-head Alembic chain (`base` -> `52711de87331` -> `2503e1eb9769`) against `stockpile_test_db` and live multi-process TCP `uvicorn` + `next start` E2E (`tests/test_stage07_e2e_acceptance.py`) using explicitly labelled `synthetic_stage07_acceptance` fixtures (`147` backend tests + `8` frontend tests passing).
  - Replaced build-time `rewrites()` with `skipTrailingSlashRedirect: true` + runtime hardened `/api/v1/*` proxy (`frontend/app/api/[...path]/route.ts`, `frontend/lib/proxy.ts`), added JWT `jti` (`uuid4()`), verified real Chromium UI workflows across all pages, idempotent + concurrent `[200, 409]` approvals, closed-ledger reconciliation (`₹5,000` `PAPER` mode), `3` hard `422` RiskEngine vetoes + `AuditLog` persistence, `404` IDOR isolation, `0` DB leaks across all `24` domain tables, and QA `APPROVED`.

---

## Phase 1 (`P2`) — Quantitative Research & Intelligence (`Stage 1.3` Complete; Awaiting `Stage 1.4` Authorization)

Roadmap specification: [PHASE1_ROADMAP.md](./PHASE1_ROADMAP.md) (`Stages 1.1–1.8`; implementation frozen until explicit stage authorization).

- [x] **Stage 1.1 ([PHASE1_STAGE_1_1_REPORT.md](./PHASE1_STAGE_1_1_REPORT.md)):** Point-in-time historical market-data architecture (`4adebb6a26ed` applied to `stockpile_db` post-backup in Stage 1.2 Part A and on `stockpile_test_db`), survivorship-free universe (`ListingStatus`, `listed_date`/`delisted_date`, `btree_gist` non-overlapping `index_constituents`, `ingestion_batches`), hardened `Decimal`/OHLCV validation, offline `SyntheticResearchProvider` & `LocalCSVDataProvider`, `GET /api/v1/data/batches`, `159` backend tests passing, and QA `APPROVED`.
- [x] **Stage 1.2 ([PHASE1_STAGE_1_2_REPORT.md](./PHASE1_STAGE_1_2_REPORT.md)):** Corporate actions (`CorporateActionType`, `CorporateAction`, `58e28da1e0db` initially verified on `stockpile_test_db`, then authorized & applied to `stockpile_db` in Stage 1.2.1), strictly backward point-in-time OHLCV adjuster (`backend/app/data/normalization/`), cash-dividend payout separation, point-in-time `MarketCapHistory`, non-overwriting `Fundamental` filing revisions (`NULLS NOT DISTINCT`, post-15:30 IST next-session cutoff), `GET /api/v1/data/corporate-actions/{symbol}`, `170` backend tests passing, and QA `APPROVED`.
- [x] **Stage 1.2.1 ([PHASE1_STAGE_1_2_1_REPORT.md](./PHASE1_STAGE_1_2_1_REPORT.md)):** Authorized `stockpile_db` upgrade `4adebb6a26ed -> 58e28da1e0db` post-backup (`stockpile_db_4adebb6a26ed.dump`), hardened `adjust_ohlcv_as_of` duplicate/conflict/single-instrument validation, enforced provenance-conflict checks on corporate-action & market-cap ingestion (`assert_matching_provenance`), propagated `NON_PIT_LEGACY_ROW`/`SYNTHETIC_FUNDAMENTAL_DATA` quant-universe warnings via `AnalysisService`, `173` backend tests passing, and QA `APPROVED`.
- [x] **Stage 1.3 ([PHASE1_STAGE_1_3_REPORT.md](./PHASE1_STAGE_1_3_REPORT.md)):** Completed Workstreams 1–6: deterministic chronological next-open engine (`backend/app/backtesting/`), `india_delivery_configurable_v1` / `stage05_paper_v1` Decimal costs, `T+1` settlement without downsizing, causal circuit/split-adjusted `ADV_20` gates, FIFO lots, pre-split dividend receivables, fail-closed `RIGHTS`/`MERGER`/unresolved delistings, reconciled `BacktestMetrics`, `33c8a72e4933` persistence on both `stockpile_test_db` and post-backup `stockpile_db` (`0` rows), `/api/v1/backtests/*` with IDOR/`Idempotency-Key`/`PAPER` enforcement, live Uvicorn + PostgreSQL E2E verification (`tests/test_stage13_e2e_integration.py`), **`214` backend tests passing (`41` Stage 1.3 tests)**, `89` Mypy files clean, Stage 1.3 Ruff clean, `alembic check` clean, and independent QA `GO / APPROVED`.
- [ ] **Stage 1.4 (Next — Awaiting Authorization):** Multi-stock cross-sectional factor research (Rank IC, ICIR, Newey-West $t$-stats, quintile spreads, turnover) and persistence.
- [ ] **Stage 1.5:** Causal historical `MarketRegime` series persistence and static-vs-regime weight walk-forward ablation.
- [ ] **Stage 1.6:** Multi-stock ML panel training, walk-forward calibration gates, SHAP explainability, PostgreSQL `ModelRegistry` promotion gates, and runtime wiring (`backend/app/engines/prediction/`).
- [ ] **Stage 1.7:** Shrinkage covariance + constrained portfolio optimization and whole-share `PENDING` `TradeProposal` batch staging.
- [ ] **Stage 1.8:** Read-only DB-grounded AI research assistant (`backend/app/ai/`), research/explainability Next.js views, synthetic data watermarks, and QA sign-off.

### Stage 1.3 Non-Blocking & Scalability Observations (Open Carry-Forward)
- [ ] Enforce explicit instrument-count bounds on `all_eligible` and `index_constituents` universes (matching the `<= 500` guard on `explicit_instruments`).
- [ ] Evaluate async background-job queue execution for multi-year/broad-universe backtests (currently runs synchronously within HTTP requests via `asyncio.to_thread`).
- [ ] Address populated-installation migration compatibility if `33c8a72e4933` is ever applied to non-empty legacy databases (`13` added `NOT NULL` columns without `server_default`, `backtest_trades.charges` `SET NOT NULL`, and destructive/precision-truncating `downgrade()`).
- [ ] Drop or consolidate redundant non-unique `ix_backtest_equity_points_run_date` index on `backtest_equity_points` (already covered by `uq_backtest_equity_points_run_date`).
- [ ] Isolate `cleanup_ws5_fixture` identifiers if parallel `pytest -n` test execution is later introduced (current keys assume sequential pytest runs).
- [ ] Keep direct `PaperTradingService`, live `/api/v1/analysis/*` fallback tests (`tests/test_paper_trading_and_stage05.py`, `tests/test_analysis_integration.py`), and PIT `15:30 IST` fundamental assertions (`tests/test_stage13_backtesting.py`) maintained or optionally exercised directly in live E2E runs; remember `ALEMBIC_DATABASE_URL` / repo-root invocation when running Alembic (`ADR-010`).
- [ ] Resolve `64` pre-existing Phase 0 Ruff findings in untouched modules when performing dedicated lint housekeeping.

## P3 — Production Hardening & Broker Readiness (Later)

- [ ] **Security & Deployment Hardening (Remainder):** Restrict non-local CORS origins via env config, add API/auth rate limiting, align `docker-compose.yml` frontend command/volume with `frontend/Dockerfile` standalone `node server.js` + add `.dockerignore`/`HEALTHCHECK`, verify Docker Compose build/boot on a Docker-enabled host, and polish minor proxy `//`/timeout checks (`Argon2id` password migration completed in Stage 0.6).
- [ ] Market-data provider due diligence, official vendor/exchange licensing, and production feed integration (replacing unverified research assumptions, synthetic/`local_unverified` datasets, and `PRI`-only index comparisons with licensed `NSE`/`BSE` & `TRI` data).
- [ ] Validate `india_delivery_configurable_v1` exchange/broker/statutory tariff parameters against live verified fee schedules (`is_verified_exchange_tariff=False` placeholder assumptions).
- [ ] `APScheduler` daily close ingestion & 18:00 IST scan (`backend/app/scheduler/`).
- [ ] Long-running paper trading soak test, monitoring/alerting, broker licensing & regulatory/SEBI review before any live consideration.
