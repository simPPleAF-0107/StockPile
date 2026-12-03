# StockPile — Backlog & Task Queue

**Execution Policy:** Phase 0 (Stages 0.1–0.7), Phase 1 Stages 1.1–1.3, Stage 1.4 Workstreams 1–3, and Recommendation 2A (vendor research, correction addendum & Strategy C closure memo) are complete. **Stage 1.4 WS4, Stages 1.5–1.8, Recommendation 2B, and P0–P1 implementation remain NOT authorized** until explicit owner approval per item. Canonical PostgreSQL identity: `stockpile_db` / `stockpile_test_db`, role `stockpile`.

**Stage Roadmap:**
- **Phase 0 (`Stages 0.1–0.7`, Complete):** Baseline audit (`0.1`), database/ingestion integrity (`0.2`, `52711de87331`), financial/risk/ML correctness (`0.3`), canonical `AnalysisResult` (`0.4`), paper-trading persistence (`0.5`, `2503e1eb9769`), frontend auth/UI (`0.6`), and live E2E acceptance (`0.7`)
- **Phase 1 — Stage 1.1 (Complete):** Survivorship-free universe & historical market data (`4adebb6a26ed`)
- **Phase 1 — Stage 1.2 & 1.2.1 (Complete):** Corporate actions, PIT fundamentals (`58e28da1e0db`), and defensive hardening
- **Phase 1 — Stage 1.3 (Complete):** Chronological backtesting engine, persistence (`33c8a72e4933`), API, and live E2E verification
- **Phase 1 — Stage 1.4 `WS1–WS3` (Complete & Accepted, `L1_TECHNICAL` Only):** Multi-stock research blueprint (`WS1`), PIT panel & `21`-spec `22`-field `FACTOR_REGISTRY` (`WS2`), statistical inference (`1/T` PSD Bartlett HAC, MC Type-I, JT `K`-tranches, BY/Holm/DSR), causal regime HAC, purged splits & Level 3 adapter (`WS3`)
- **Recommendation 2A (Complete — Research & Planning Only):** Indian market-data vendor/licensing research, correction addendum, and Strategy C Hybrid decision memo (`2B` gated; **Stage 1.4 WS4 remains NOT authorized**)

---

## Phase 0 — Critical Verified Bugs (Stages 0.1–0.7 — Complete)

- [x] **Stages 0.2–0.3:** Schema/loader alignment (`52711de87331`), Fundamental (`piotroski_f_score_detailed`, Altman Z'' exclusions), `RiskEngine` hard gates & `instrument_id` alignment, Supertrend/TechnicalScorer/`CompositeScorer` coverage & multi-veto fixes, purged/val-calibrated ML validation (`ml/`).
- [x] **Stage 0.4:** Canonical `AnalysisResult` Pydantic contract (`ADR-008`), DB-first `AnalysisService`, `/api/v1/analysis/*`.
- [x] **Stage 0.5:** Default-off external provider boundary (`analysis_allow_provider_fallback=False`), `2503e1eb9769`, `Decimal` transactional `PaperTradingService` (`FOR UPDATE`, `Idempotency-Key`, live risk revalidation).
- [x] **Stages 0.6–0.7:** Argon2id (`bcrypt` legacy upgrade), `HttpOnly` refresh cookies + JWT `jti`, runtime SSRF-hardened Next.js `/api/[...path]` proxy, 7 UI routes wired, live Uvicorn + Next E2E acceptance.

---

## Phase 1 (`P2`) — Quantitative Research, Data & Intelligence

- [x] **Stage 1.1 ([PHASE1_STAGE_1_1_REPORT.md](./PHASE1_STAGE_1_1_REPORT.md)):** Survivorship-aware `Instrument` lifecycle, GiST `[effective_from, effective_to)` `index_constituents`, SHA-256 `ingestion_batches`, offline `SyntheticResearchProvider` & `LocalCSVDataProvider`, `GET /api/v1/data/batches` (`4adebb6a26ed`).
- [x] **Stage 1.2 & 1.2.1 ([PHASE1_STAGE_1_2_REPORT.md](./PHASE1_STAGE_1_2_REPORT.md), [PHASE1_STAGE_1_2_1_REPORT.md](./PHASE1_STAGE_1_2_1_REPORT.md)):** `CorporateAction`, backward `adjust_ohlcv_as_of`, cash dividends, `MarketCapHistory`, revision-tracked `Fundamental` (`<15:30 IST`), `assert_matching_provenance`, PIT warning propagation (`58e28da1e0db`).
- [x] **Stage 1.3 ([PHASE1_STAGE_1_3_REPORT.md](./PHASE1_STAGE_1_3_REPORT.md)):** Chronological next-open `BacktestEngine`, `CostSchedule` (`india_delivery_configurable_v1` / `stage05_paper_v1`, `is_verified_exchange_tariff=False`), `T+1` settlement, FIFO lots, dividend receivables, fail-closed `RIGHTS`/`MERGER`/unresolved delistings, `33c8a72e4933`, `/api/v1/backtests/*` (`7` routes), live E2E acceptance (`214` tests passing).
- [x] **Stage 1.4 `WS1–WS3` ([WS1](./PHASE1_STAGE_1_4_WORKSTREAM_1_REPORT.md), [WS2](./PHASE1_STAGE_1_4_WORKSTREAM_2_REPORT.md), [WS3](./PHASE1_STAGE_1_4_WORKSTREAM_3_REPORT.md)):** Master blueprint (`WS1`), hardened Stage 1.1 loaders & INR-only checks, `21` static `22`-field `FactorSpec`s (`FACTOR_REGISTRY`), `PITPanelBuilder`, PSD `1/T` Bartlett HAC, MC Type-I calibration, JT `K`-tranches, BY/Holm/DSR, causal regime HAC, purged/embargoed `HoldoutLockRegistry`, `FactorQuintileStrategy` + `L3a`/`EqualWeight`/`L3b`, `_load_dataset_core` `<= 500` universe bound, `_CausalBacktestAdjustmentCache` (`5.77x` speedup), `248/248` tests passing, dual Quant + QA `GO`.
- [x] **Recommendation 2A ([Vendor Research](./PHASE1_RECOMMENDATION_2A_VENDOR_RESEARCH.md), [Correction Addendum](./PHASE1_RECOMMENDATION_2A_CORRECTION_ADDENDUM.md), [Strategy C Memo](./PHASE1_RECOMMENDATION_2A_DEPLOYMENT_STRATEGY_MEMO.md)):** Exchange/vendor research, NSE Non-Display (`w.e.f. 2026-04-01`) & BSE (`Feb 2025`) tariff isolation, CMIE/CMOTS/Accord/Capitaline/FinEdge evidence audit, Strategy C Hybrid planning baseline.
- [ ] **Recommendation 2B (Blocked on `Gate 1` Written Rulings & Owner Approval):** Send formal clarification inquiries (NSE Non-Display/Derived-Data, NSE Indices, BSE Self Data Feed/Index Services, CMIE, CMOTS, Accord `ACE Datafeed`, FinEdge); audit sample extracts (`>= 5` active + `>= 3` delisted); approve Phase-1 internal data contract & authorized adapter (`replacing NSEDataProvider stub`), unlocking `L2–L4`.
- [ ] **Stage 1.4 WS4 (NOT Authorized):** PostgreSQL Research Registry ORM + Alembic migration (`fundamentals` `total_equity`/`ebit`/`ebitda`/`total_debt`/`cash_and_equivalents`/`monetary_unit`/provenance + `market_indices.return_type` + `panel.py:277-284` `n_cur == 0` edge fix) & bounded `/api/v1/research/*` endpoints.
- [ ] **Stage 1.5 (NOT Authorized):** Causal historical `MarketRegime` series persistence and static-vs-regime weight walk-forward ablation.
- [ ] **Stage 1.6 (NOT Authorized):** Remediate `4` logged PIT/purge defects in `ml/features/feature_builder.py`, train/calibrate on licensed `L2+` data, wire SHAP explainability & `ModelRegistry` promotion gates (`replacing ml_score = None`).
- [ ] **Stage 1.7 (NOT Authorized):** Shrinkage covariance + constrained portfolio optimization and whole-share `PENDING` `TradeProposal` batch staging.
- [ ] **Stage 1.8 (NOT Authorized):** Read-only DB-grounded AI research assistant (`backend/app/ai/`, replacing `"ArthNex AI"` `/assistant/query` stub) & explainability UI.

---

## Frontend Exposure, Hardening & Operational Carry-Forward (Awaiting Authorization)

### P1 — Frontend Catch-Up on Existing Backend Capabilities
- [ ] Build UI screens over existing Stage 1.3 `/api/v1/backtests/*` (`7` routes), `/api/v1/watchlists/*` (`3` routes + missing `DELETE`/list-items), and `/api/v1/data/*` (`2` routes) with clear `is_synthetic` / `L1_TECHNICAL` / `is_verified_exchange_tariff=False` disclosures.
- [ ] Deduplicate concurrent `/analysis`, `/technical`, and `/fundamental` requests in `frontend/app/stock-analysis/page.tsx`.

### P0/P3 — Security, Infrastructure & Performance Hardening
- [ ] Add `PRODUCTION` validator in `backend/app/config.py` rejecting default `secret_key` and `debug=True`; configure env-driven CORS in `backend/app/main.py`.
- [ ] Add `/auth/*` rate limiting and server-side JWT `jti` revocation on logout/refresh rotation.
- [ ] Map `_load_dataset_core` `ValueError` (`> 500` universe cap, already enforced in WS3 `data_loader.py`) to HTTP `422` in `BacktestService`, and decouple `POST /api/v1/backtests/` `AsyncSession`/HTTP lifecycle via DB-backed async status tracking before introducing external worker queues.
- [ ] Implement `PortfolioSnapshot` daily persistence writer (fixing live drawdown anchoring to `initial_capital`), eliminate N+1 `MarketPrice` loops in `portfolio.py`/`endpoints.py`/`PaperTradingService`, and move `/scanner/run` latest-date filtering to SQL.
- [ ] Fix `docker-compose.yml` frontend command/volume mismatch with `frontend/Dockerfile` standalone `node server.js`, add `.dockerignore`/healthchecks, verify Docker Compose on a Docker-enabled host, and configure CI.
- [ ] Clean up minor housekeeping when scoped: `panel.py:277-284` `n_cur == 0` edge, redundant `ix_backtest_equity_points_run_date`, `33c8a72e4933` legacy backfill compatibility note, `64` Phase 0 Ruff findings, ESLint v9 flat config migration, `TechnicalSignal`/`PortfolioSnapshot` `Decimal` annotations, and `NSEDataProvider` metadata / `"ArthNex AI"` brand remnants.
- [ ] Complete SEBI RA/IA vs. quantitative-software legal review, verified exchange/broker tariff schedules (`is_verified_exchange_tariff=True`), and long-running soak/monitoring checks before any commercial external launch.
