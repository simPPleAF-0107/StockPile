# STOCKPILE — MASTER PROJECT HANDOFF
**Project Continuity Document | Updated: 2026-12-03 (IST)**

**Purpose:** Transfer the complete, verified technical, architectural, operational, and decision-making state of StockPile into a new conversation. Treat this document as the authoritative continuity briefing alongside the repository's canonical docs. Continue from the verified project state; do **not** restart the project, weaken quantitative/epistemic gates, alter `TRADING_MODE=PAPER`, or rebuild completed stages without an explicit owner-approved defect or scope authorization.

---

# 1. PROJECT IDENTITY & NON-NEGOTIABLE INVARIANTS

## 1.1 Product

- **Name:** **StockPile** *(early scaffolding references to `"ArthNex AI"` remain in a few docstrings, `pyproject.toml`, `frontend/package.json`, `.agents/hooks/pre_tool_guard.py`, and the `/api/v1/assistant/query` stub)*
- **Category:** Institutional-grade Indian equity (`NSE` / `BSE`) investment intelligence, quantitative research, and human-approved paper trading platform (`INR`)
- **Primary Goal:** Provide evidence-backed market intelligence, stock analysis, cross-sectional factor research, corporate-action-aware historical data, point-in-time (`PIT`) financial statement analysis, market regime analysis, reproducible backtesting, portfolio/risk intelligence, and a grounded AI research assistant. Paper trading is a supporting validation workflow — StockPile is not merely a paper-trading app.

## 1.2 Non-Negotiable Core Invariants

1. **Operating Mode & Capital:** `TRADING_MODE=PAPER` enforced across [config.py](../backend/app/config.py#L94-L102), [paper_trading_service.py](../backend/app/services/paper_trading_service.py#L174-L180), [backtest_service.py](../backend/app/services/backtest_service.py#L585-L586), and [.agents/hooks/pre_tool_guard.py](../.agents/hooks/pre_tool_guard.py). Default initial capital = **`INR 5,000`**. Leverage, short selling, derivatives, and automatic/live execution are prohibited.
2. **Data & Epistemic Cap (`L1_TECHNICAL` Only):** Both canonical PostgreSQL databases currently hold **`0` domain rows** and `data/` holds **`0` files**. External provider fallback is default-off (`analysis_allow_provider_fallback=False`, `is_external_provider_permitted=False`). All completed backtesting and factor research currently operate strictly at **`L1_TECHNICAL`** on deterministic synthetic fixtures (`is_synthetic=True`, `is_official_feed=False`). **Never** report synthetic results as genuine NSE/BSE empirical alpha (`L2–L4` remain blocked until licensed survivorship-free historical feeds are ingested).
3. **Human-in-the-Loop Execution:** Only human-created `PENDING` `TradeProposal`s explicitly approved by the owner execute paper orders after `RiskEngine.validate_trade` revalidation, `SELECT ... FOR UPDATE` row locking, and `Idempotency-Key` checks.
4. **Evidence & Integrity Standards:** Every recommendation or analytical result must communicate conclusion, rationale, supporting evidence/provenance, data freshness/coverage, uncertainty, downside risks, invalidation triggers, and limitations. Never fabricate prices, scores, confidence, or performance; keep missing data distinct from genuine `0`.

---

# 2. ENVIRONMENT, GIT & DATABASE STATE

## 2.1 Development Setup

- **Host:** Windows (`d:\Projects\StockPile`), Python `3.11.9` in `.venv` (`.\.venv\Scripts\python.exe`), PostgreSQL `18.6`, Node.js / npm / Next.js 15 in `frontend/`.
- **Docker CLI/Daemon:** Unavailable on this host (Docker builds/compose boots remain unverified locally).
- **Main coding environment:** Google Antigravity (`AGENTS.md`, `GEMINI.md`, `CLAUDE.md`, `.agents/`).

Standard verification commands (run from repository root `d:\Projects\StockPile`):

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -q
.\.venv\Scripts\python.exe -m compileall -q backend ml tests
.\.venv\Scripts\python.exe -m mypy --no-incremental --cache-dir="" --explicit-package-bases backend/app ml
.\.venv\Scripts\python.exe -m ruff check --no-cache <changed-files>
```

Frontend checks (from `frontend/`):

```powershell
npx tsc --noEmit
npm run lint
npm test
npm run build
```

## 2.2 Git Branch & Milestone Lineage

- **Branch:** `main`
- **Key Recent Lineage:** `b02b5cb` (Stage 1.2) -> `e507d92` (Stage 1.3 WS3) -> `824e150` (Stage 1.3 WS4–6) -> `1b2a058` (Stage 1.4 WS1) -> `857d038` (Stage 1.4 WS2) -> `4b73978` (README) -> `e4a5a0d..46bce5d` (Stage 1.4 WS3 committed & accepted + initial handoff sync) -> Recommendation 2A reports & workspace doc sync.

## 2.3 Database Identity & Isolation

| Database | Role | Purpose | Verified Revision / State |
|---|---|---|---|
| `stockpile_db` | `stockpile` | Main development database | `33c8a72e4933 (head)` — `30` tables (`29` domain + `alembic_version`), `10` enums, `0` rows |
| `stockpile_test_db` | `stockpile` | Migration & test database | `33c8a72e4933 (head)` — `30` tables (`29` domain + `alembic_version`), `10` enums, `0` rows |
| `stockpile` | — | Legacy/original database | Untouched — do not modify |
| `munchly` | — | Separate project database | Untouched — do not modify |

- **PostgreSQL Host:** `localhost:5432` (`postgresql-x64-18`).
- **Alembic Chain:** `52711de87331 -> 2503e1eb9769 -> 4adebb6a26ed -> 58e28da1e0db -> 33c8a72e4933 (head)`.
- **Security Rule:** Never request, print, commit, or expose `.env` contents or database passwords. No destructive DB resets, truncations, or unapproved migrations on `stockpile_db`.

---

# 3. ANTIGRAVITY PROJECT CONFIGURATION

The repository maintains lean, structured agent governance (do **not** rebuild it):
- **Root Pointers:** [AGENTS.md](../AGENTS.md), [GEMINI.md](../GEMINI.md), [CLAUDE.md](../CLAUDE.md)
- **Permanent Rules (`.agents/rules/`):** `01-engineering-standards.md`, `02-financial-integrity.md`, `03-token-efficiency.md`, `04-security-and-reliability.md`
- **On-Demand Domain Skills (`.agents/skills/`):** `quantitative-finance`, `indian-market-data`, `technical-analysis`, `fundamental-analysis`, `ml-financial-modeling`, `backtesting-validation`, `portfolio-risk`, `financial-ui`, `financial-data-validation`, `indian-securities-compliance`, `integration-debugging` (load progressively only when entering a domain)
- **Specialist Subagents:** `quant-researcher`, `ml-engineer`, `backend-architect`, `qa-security-engineer` (`qa-security-engineer` remains strictly read-only)
- **Hooks & MCP:** `.agents/hooks/pre_tool_guard.py` / post-tool checks protect against live-mode edits and catastrophic actions; `.agents/mcp_config.json` contains disabled template entries.

---

# 4. NON-NEGOTIABLE FINANCIAL & ENGINEERING RULES

1. **Risk Engine Defaults (`RiskEngine`):** Max risk per position `0.5%`, max single-stock allocation `20%`, max sector allocation `35%`, max drawdown `5%`, min cash reserve `10%`, max data age `2` trading days, min `ADV_20` `10,000` shares. Never weaken fail-closed gates.
2. **Data Provenance & Provider Boundary:** No production NSE/BSE vendor is selected or licensed yet. Keep `analysis_allow_provider_fallback=False` and `is_external_provider_permitted=False`. Offline providers (`SyntheticResearchProvider`, `LocalCSVDataProvider`) must stay explicitly tagged (`provenance_tier`, `is_synthetic`, `is_official_feed`).
3. **Point-in-Time (`PIT`) Discipline:** Zero look-ahead bias across prices, corporate actions, fundamental filings (`published_at` + `<15:30 IST` cutoff via `IndianMarketCalendar.next_trading_day`), market cap / share counts, index membership (`[effective_from, effective_to)`), regimes, and portfolio state. Never backfill current index constituents, share counts, or future restatements.
4. **Financial Arithmetic:** Use `Decimal` (`FEE_QUANT=0.000001`, `PRICE_QUANT=0.0001`, `CASH_QUANT=0.01`, `ROUND_HALF_UP`) for accounting, fees, prices, and ledger entries; vectorized simple returns (`NumPy`/`Pandas`) for cross-sectional research panels; never convert missing data into `0` or neutral `50` without documented methodology.

---

# 5. COMPLETED & VERIFIED ARCHITECTURE (`ADR-001` TO `ADR-017`)

Do **not** reopen or redesign these completed foundations unless addressing a specific verified defect:

## 5.1 Repository Map

- `backend/app/` — `api/` (`auth`, `analysis`, `market`, `portfolio`, `proposals`, `backtests`, `data`, `endpoints`), `core/` (`security`, `market_calendar`), `database/models/`, `data/` (`providers`, `ingestion`, `normalization`, `validation`), `engines/` (`contracts`, `fundamental`, `technical`, `quant`, `risk`, `scoring`, `sentiment`, `prediction` stub), `services/` (`analysis`, `paper_trading`, `backtest`), `portfolio/`, `backtesting/`, `research/` (Stage 1.4), plus empty stubs (`ai/`, `scheduler/`, `trading/`, `engines/prediction/`, `database/repositories/`).
- `frontend/` — Next.js 15, TypeScript, Tailwind CSS dark terminal UI (`app/`, `components/`, `lib/proxy.ts`, `services/api.ts`, `types/`, `tests/`).
- `ml/` — `features/feature_builder.py`, `training/trainer.py`, empty `artifacts/`.
- `tests/` — Pytest suites covering Phases 0–1.

## 5.2 Phase 0 (`Stages 0.1–0.7` — Complete & QA-Approved)

- **Stage 0.1–0.2 (`52711de87331`):** Baseline setup, initial `24`-table ORM/schema, ISO 6166 ISIN and provenance/OHLCV validation (`ADR-010`).
- **Stage 0.3 (`ADR-011`):** Corrected fundamental missing-evidence semantics, `piotroski_f_score_detailed` (distinguishing `0/9` from missing criteria), Altman Z'' (excluding Financial Services & proxy fabrication), Supertrend/RSI/Ichimoku/TechnicalScorer, factor coverage renormalization, `RiskEngine` alignment & hard gates, and purged/val-calibrated ML validation (`ml/`).
- **Stage 0.4 (`ADR-008`):** Canonical Pydantic `AnalysisResult`, DB-first `AnalysisService`, atomic `stock_analyses` persistence, and `/api/v1/analysis/*`.
- **Stage 0.5 (`2503e1eb9769`, `ADR-012`):** Default-off external provider boundary (`analysis_allow_provider_fallback=False`), Decimal `PaperTradingService` (`FOR UPDATE`, `Idempotency-Key`, live DB/ADV/IST risk revalidation, commit-before-HTTP audits), DB scanner & portfolio/risk endpoints.
- **Stage 0.6 (`ADR-013`):** Argon2id password hashing (`bcrypt` legacy check + login rehash), HS256 JWT + `HttpOnly; SameSite=Lax` refresh cookies, in-memory `accessToken`, and all 7 frontend pages wired to backend APIs.
- **Stage 0.7 (`ADR-014`):** Runtime SSRF-hardened Next.js App Router proxy (`/api/[...path]/route.ts`, `skipTrailingSlashRedirect: true`), JWT `jti` (`uuid4()`), Chromium E2E acceptance, concurrent `[200, 409]` approvals, IDOR `404` isolation, and zero-leak DB verification.

## 5.3 Phase 1 (`Stages 1.1–1.4 WS3` & `Recommendation 2A`)

- **Stage 1.1 (`4adebb6a26ed`, `ADR-015`):** Survivorship-aware `Instrument` (`ListingStatus`, `listed_date`, `delisted_date`), non-overlapping `[effective_from, effective_to)` PostgreSQL `btree_gist` `ExcludeConstraint` on `index_constituents`, SHA-256 `ingestion_batches` idempotency, `LocalCSVDataProvider` & `SyntheticResearchProvider`, `GET /api/v1/data/batches`.
- **Stage 1.2 / 1.2.1 (`58e28da1e0db`, `ADR-016`):** `CorporateAction` (`SPLIT`, `BONUS`, `DIVIDEND`, `RIGHTS`, `MERGER`, `SYMBOL_CHANGE`), `MarketCapHistory`, revision-tracked `Fundamental` (`filing_revision`, `is_consolidated`, `is_restated`, `published_at >= period_end_date`), causal backward OHLCV adjuster (`adjust_ohlcv_as_of`), PIT `<15:30 IST` selection, provenance-conflict guards (`assert_matching_provenance`), PIT quant-universe warning propagation, and `GET /api/v1/data/corporate-actions/{symbol}`.
- **Stage 1.3 (`33c8a72e4933`, `ADR-017`, [PHASE1_STAGE_1_3_REPORT.md](./PHASE1_STAGE_1_3_REPORT.md)):** Chronological next-open (`t -> t+1`) `BacktestEngine`, `CostSchedule` (`india_delivery_configurable_v1` & `stage05_paper_v1`, explicitly `is_verified_exchange_tariff=False`), slippage, FIFO lots (`BacktestTrade`), `T+1` `settled_cash`/`unsettled_cash`, pre-split dividend receivables (`DividendReceivable`), fail-closed `RIGHTS`/`MERGER`/unresolved delisting gates, reconciled `BacktestMetrics`, `BacktestRun` & `BacktestEquityPoint` persistence, IDOR/idempotent `/api/v1/backtests/*` (`7` routes), and live Uvicorn + PostgreSQL E2E acceptance (`stockpile_db` migrated cleanly post-backup).
- **Stage 1.4 (`WS1–WS3` Complete & Owner-Accepted, `L1_TECHNICAL` Only):**
  - **WS1 (`1b2a058`, [PHASE1_STAGE_1_4_WORKSTREAM_1_REPORT.md](./PHASE1_STAGE_1_4_WORKSTREAM_1_REPORT.md)):** Master research methodology, statistical estimator, data feasibility, and PostgreSQL schema specification (owner decisions ratified).
  - **WS2 (`857d038`, [PHASE1_STAGE_1_4_WORKSTREAM_2_REPORT.md](./PHASE1_STAGE_1_4_WORKSTREAM_2_REPORT.md)):** Hardened batch secret scrubbing & INR-unit checks (`batches.py`, `fundamental_loader.py`), bounded `load_research_dataset_bundle_from_db`, static `FACTOR_REGISTRY` containing **`21` canonical `22`-field `FactorSpec` specifications** (`5` Tier-A primaries), 7-code missingness precedence (`4->5->6->7->1->2->3`), `_CausalCleanSliceCache`, SEBI LODR single-track PIT TTM (`fundamentals.py`), dual forward-return/delisting-stress engine (`forward_returns.py`), **`20`-field `PITPanel`** (`panel.py`) / `23`-field `ProcessedCrossSectionDate` (`processor.py`), and `N=36, T=1,008` L1 synthetic fixture (`tests/fixtures/stage14_synthetic_fixture.py`).
  - **WS3 (`e4a5a0d..4406e47`, [PHASE1_STAGE_1_4_WORKSTREAM_3_REPORT.md](./PHASE1_STAGE_1_4_WORKSTREAM_3_REPORT.md)):** Completed, owner-accepted, and committed; remediated all 5 Low + 3 Info WS2 items; pure-NumPy PSD `1/T` Bartlett HAC, 4-scenario MC Type-I calibration, non-overlapping IC/ICIR (`sqrt(252/h)`), `p_cons`, JT `K`-tranches, Holm-Bonferroni & BY + `TrialCounterLedger`, periodic DSR (`stats.py`); causal regime-dummy HAC OLS (`regimes.py`); Track A/B purged/embargoed `HoldoutLockRegistry` (`splits.py`); `FactorQuintileStrategy` + dual `L3a`/`EqualWeight`/`L3b` adapter (`backtest_adapter.py`, `strategies.py`); unified `_load_dataset_core` `<= 500` instrument bound (`data_loader.py`); and `_CausalBacktestAdjustmentCache` (`5.77x` per-call speedup, bit-identical Stage 1.3 output). Dual `quant-researcher` and `qa-security-engineer` **`GO`**.
  - **WS4:** **NOT authorized.**
- **Recommendation 2A (Complete — Research & Planning Only):**
  - [PHASE1_RECOMMENDATION_2A_VENDOR_RESEARCH.md](./PHASE1_RECOMMENDATION_2A_VENDOR_RESEARCH.md), [PHASE1_RECOMMENDATION_2A_CORRECTION_ADDENDUM.md](./PHASE1_RECOMMENDATION_2A_CORRECTION_ADDENDUM.md), and [PHASE1_RECOMMENDATION_2A_DEPLOYMENT_STRATEGY_MEMO.md](./PHASE1_RECOMMENDATION_2A_DEPLOYMENT_STRATEGY_MEMO.md): Audited direct NSE/BSE/Index licensing (`NSE Non-Display` `w.e.f. 2026-04-01`, `BSE Domestic Tariff Feb 2025`), CMIE (`ProwessIQ` vs `Prowessdx`), CMOTS, Accord Fintech, Capitaline, FinEdge, EODHD, TrueData/GFDL, institutional terminals, and non-compliant broker/screener channels; retained an unranked shortlist (no vendor selected) and established **Strategy C (Hybrid: internal research validation followed by a separately licensed commercial data layer)** as the planning baseline (`2B` gated on written rulings/quotes).

---

# 6. VERIFICATION BASELINE (LATEST OBSERVED RESULTS)

- **Last Full Backend Pytest Run (recorded in [PHASE1_STAGE_1_4_WORKSTREAM_3_REPORT.md](./PHASE1_STAGE_1_4_WORKSTREAM_3_REPORT.md), post-WS3 final edit):**
  - `.\.venv\Scripts\python.exe -m pytest tests/ -q` -> **`248 passed in 482.43s`** (`0` failed, `0` skipped — covering `41` Stage 1.3, `23` Stage 1.4 WS2 pytest items [`21` test functions], `11` Stage 1.4 WS3, and `173` Phase 0–1.2.1 tests).
  - Independent `quant-researcher` and `qa-security-engineer` both returned **`GO`** (`0 Critical / 0 High / 0 Medium`).
- **Read-Only Checks Verified Directly on 2026-12-02:**
  - `.\.venv\Scripts\python.exe -m mypy --no-incremental --cache-dir="" --explicit-package-bases backend/app ml` -> **`Success: no issues found in 106 source files`** (with 2 existing untyped-body notes at [registry.py#L27-L28](../backend/app/data/providers/registry.py#L27-L28)).
  - `.\.venv\Scripts\python.exe -m ruff check --no-cache --statistics backend ml tests` -> **`64` pre-existing Phase 0 lint items** (`41 F401`, `12 I001`, `10 UP007`, `1 UP017`; exit `1`). Stage 1.3 & Stage 1.4 modules have `0` Ruff errors.
  - `frontend`: `npx tsc --noEmit` -> exit `0`; `npm run lint` (`next lint`) -> `✔ No ESLint warnings or errors` (`frontend/.eslintrc.json` uses legacy extends config alongside `eslint` `^9.17.0` in `package.json`).
  - PostgreSQL `SET TRANSACTION READ ONLY` across `stockpile_db` and `stockpile_test_db`: both at **`33c8a72e4933`**, **`30` total tables (`29` domain tables + `alembic_version`)**, **`10` enums**, **`0` domain rows (`non_empty={}`)**.
  - Local artifact checks: `data/` has `0` files; `ml/artifacts/` has `0` files.

---

# 7. COMPLETE AUDIT FINDINGS (VERIFIED GAPS, BUGS & TECH DEBT)

## A. Empty Stubs & Unwired Modules
- `backend/app/{ai,scheduler,trading,engines/prediction,database/repositories}/__init__.py` — 1-line stubs (`0` runtime logic).
- `POST /api/v1/assistant/query` ([endpoints.py#L552-L589](../backend/app/api/endpoints.py#L552-L589)) — hardcoded keyword `if/elif` returning `"ArthNex AI"` canned text (`ollama_base_url`/`ollama_model` in [config.py#L81-L82](../backend/app/config.py#L81-L82) are unused).
- `NSEDataProvider` ([nse.py#L27-L85](../backend/app/data/providers/nse.py#L27-L85)) — price/index/search methods return empty DataFrames/lists (`# TODO`), yet `get_provider_info()` sets `is_official_feed=True`; `ProviderRegistry.get_primary()` ([registry.py#L49-L51](../backend/app/data/providers/registry.py#L49-L51)) hardcodes `"yahoo"` ignoring priority.
- `SentimentAnalyzer` ([sentiment/engine.py](../backend/app/engines/sentiment/engine.py)) — pure keyword bag (no negation awareness; `use_finbert` / `_finbert_model` are unused); `news_events` table has readers in `analysis_service.py` (`0` writers).
- `ml/` (`feature_builder.py`, `trainer.py`) — `0` saved files in `ml/artifacts/`, `0` SHAP calls, `0` imports from `backend/app/` ([analysis_service.py#L989](../backend/app/services/analysis_service.py#L989) passes `ml_score=None`); plus **4 PIT/purge defects logged for Stage 1.6** in [feature_builder.py](../ml/features/feature_builder.py) (`L22-L28`, `L54-L62`, `L234-L286`, `L449-L473`).
- `technical_signals`, `ml_predictions`, `model_registry` ORM tables have `0` callers in `backend/app/`; `portfolio_snapshots` has `0` writers (so `PaperTradingService` peak drawdown falls back to `initial_capital`).

## B. Security, Performance & Infrastructure Defects Requiring Remediation
1. **Backtest HTTP/Transaction Lifecycle (`HIGH`):** `BacktestService.create_and_run_backtest` ([backtest_service.py#L685-L688](../backend/app/services/backtest_service.py#L685-L688)) runs `BacktestEngine` inside `await asyncio.to_thread(...)` (so event loop is not synchronously blocked by simulation CPU), **but** holds a pooled `AsyncSession` and uncommitted transaction across the full HTTP request lifecycle, exposing proxies to timeouts, preventing `GET /{id}/status` from seeing `RUNNING`, saturating shared threads/DB pool under concurrency, and surfacing `_load_dataset_core` `ValueError` (`> 500` universe cap) as HTTP `500` instead of `422`.
2. **Production Config Validation Gap (`HIGH`):** [config.py#L37-L38](../backend/app/config.py#L37-L38) has no validator rejecting default `secret_key` (`"change-me-to-a-random-64-char-string"`) or `debug=True` when `app_env == Environment.PRODUCTION`; CORS in [main.py#L70-L79](../backend/app/main.py#L70-L79) is hardcoded to localhost.
3. **Broken Compose Frontend Container & Missing CI (`HIGH`):** [docker-compose.yml#L54-L71](../docker-compose.yml#L54-L71) mounts `./frontend:/app` and runs `npm run dev` on top of [frontend/Dockerfile](../frontend/Dockerfile)'s production standalone `runner` stage (`NODE_ENV=production`, `USER nextjs`). No `.github/` CI workflow exists; `redis` in `docker-compose.yml` has `0` runtime callers in `backend/app`.
4. **Auth & Query Debt (`MEDIUM`):** Stateless `POST /auth/logout` only clears cookies without revoking JWT `jti`s; `/auth/*` lacks rate limiting; `/scanner/run` ([endpoints.py#L95-L106](../backend/app/api/endpoints.py#L95-L106)) loads all `stock_analyses` rows into Python; `/portfolios/*` ([portfolio.py#L38-L49](../backend/app/api/portfolio.py#L38-L49)), `/risk/portfolio/{id}` ([endpoints.py#L281-L288](../backend/app/api/endpoints.py#L281-L288)), and `PaperTradingService` ([paper_trading_service.py#L577-L589](../backend/app/services/paper_trading_service.py#L577-L589)) execute per-holding N+1 `MarketPrice` queries.
5. **Live Paper Trading vs Backtest Divergence (`MEDIUM`):** `PaperTradingService` uses weighted-average `Holding.cost_basis` (not FIFO), `T+0` instant settlement at DB `close`, and no corporate-action replay on open live holdings (`IndianTradingCosts` defaults `flat_brokerage=20.0`, while `PaperBroker` and `PaperTradingService` pass `flat_brokerage=0.0`).
6. **Frontend Missing Pages & Duplicate Calls (`MEDIUM`):** `Sidebar.tsx` exposes `7` routes (`/`, `/market-scanner`, `/stock-analysis`, `/portfolio`, `/risk-centre`, `/approvals`, `/assistant`) with **no UI** for `/api/v1/backtests/*` (`7` routes), `/api/v1/watchlists/*` (`3` routes; missing `DELETE`/list-items), or `/api/v1/data/*` (`2` routes). `frontend/app/stock-analysis/page.tsx` ([L124-L129](../frontend/app/stock-analysis/page.tsx#L124-L129)) triggers `/analysis/{sym}`, `/technical`, and `/fundamental` concurrently; `recharts` (`^2.15.0`) in `frontend/package.json` is unused (`PriceChart.tsx` renders candlesticks only).
7. **Minor / Housekeeping (`LOW`):** `TechnicalSignal` & `PortfolioSnapshot` annotate `Numeric` columns as `float`; `backtest_equity_points` ([backtest.py#L337-L338](../backend/app/database/models/backtest.py#L337-L338)) retains `ix_backtest_equity_points_run_date` alongside `uq_backtest_equity_points_run_date`; `33c8a72e4933` `downgrade()` drops Stage 1.3 structures and truncates `charges` precision (`13` `NOT NULL` columns added without `server_default`); [panel.py#L277-L284](../backend/app/research/panel.py#L277-L284) `_CausalCleanSliceCache` has non-blocking `n_cur == 0` empty-before-action metadata edge; `64` Phase 0 Ruff findings; ESLint v9 flat config migration pending.

---

# 8. REVISED ROADMAP & AUTHORIZATION STATUS

Do **not** begin implementation, vendor outreach, procurement, or migrations without explicit owner authorization:

| Order | Track / Stage | Scope | Current Status |
| :---: | :--- | :--- | :--- |
| **1** | **Recommendation 2A** | Indian market-data vendor/licensing research, addendum & Strategy C Hybrid decision memo | **Complete (Research & Planning Only)** |
| **2** | **Recommendation 2B (`Gate 1` Prep)** | Send written NSE Non-Display/Derived-Data & vendor due-diligence inquiries; audit samples; license Phase-1 internal data feed | **Blocked / Awaiting Owner Authorization** |
| **3** | **Frontend Exposure (`Track 2`)** | Build `/backtesting`, `/watchlists`, `/data` provenance UIs over existing Stage 1.3 APIs; deduplicate `/stock-analysis` calls | **Planning Track (Awaiting Authorization)** |
| **4** | **Pre-Deployment Security & Hardening** | `config.py` prod validator, `/auth/*` rate limits & `jti` revocation, HTTP-decoupled backtest lifecycle + `422` mapping, `PortfolioSnapshot` writer, query batching, `docker-compose.yml` fix, CI | **Required before non-local hosting (Awaiting Authorization)** |
| **5** | **Stage 1.4 WS4** | PostgreSQL Research Registry ORM + Alembic migration (`fundamentals`/`market_indices` WS1 columns + `panel.py:277-284` fix) & `/api/v1/research/*` API | **NOT Authorized** |
| **6** | **Market/Company Intelligence & ML** | `NewsEvent`/sentiment, Stage 1.5 causal regimes, Stage 1.6 `feature_builder.py` PIT fixes + OOS SHAP + `ModelRegistry` | **NOT Authorized (Data-Dependent)** |
| **7** | **Advanced Capabilities** | Stage 1.7 optimizer, Stage 1.8 grounded AI assistant, WebSockets, F&O, Redis/Celery/ARQ if warranted, SEBI/broker review | **Deferred / NOT Authorized** |

---

# 9. AUTHORITATIVE REPOSITORY DOCUMENTS

- Root & Rules: `AGENTS.md`, `GEMINI.md`, `CLAUDE.md`, `.agents/rules/*.md`
- State & Decisions: `docs/PROJECT_STATE.md`, `docs/DECISIONS.md`, `docs/TODO.md`, `docs/ARCHITECTURE.md`, `docs/FINANCIAL_METHODOLOGY.md`, `docs/RISK_POLICY.md`
- Phase 0–1 Reports: `docs/PHASE0_BASELINE.md`, `docs/PHASE0_STAGE_0_{2..7}_REPORT.md`, `docs/PHASE1_ROADMAP.md`, `docs/PHASE1_STAGE_1_1_REPORT.md`, `docs/PHASE1_STAGE_1_2_REPORT.md`, `docs/PHASE1_STAGE_1_2_1_REPORT.md`, `docs/PHASE1_STAGE_1_3_{REPORT,MIGRATION_REVIEW,WORKSTREAM_3_REPORT,WORKSTREAM_4_REPORT,WORKSTREAM_5_REPORT}.md`, `docs/PHASE1_STAGE_1_4_WORKSTREAM_{1,2,3}_REPORT.md`, `docs/PHASE1_RECOMMENDATION_2A_{VENDOR_RESEARCH,CORRECTION_ADDENDUM,DEPLOYMENT_STRATEGY_MEMO}.md`

---

# 10. CONTINUATION PROTOCOL FOR NEW CONVERSATIONS

## Do Not:
- Restart the project, re-run broad Phase 0 audits, or rebuild Antigravity rules/skills/hooks.
- Recreate, reset, or truncate `stockpile_db` / `stockpile_test_db`, touch legacy `stockpile` / `munchly`, or expose `.env` / credentials.
- Change `TRADING_MODE` from `PAPER`, enable external providers without authorization, claim `L2–L4` alpha on synthetic fixtures, assume derived scores are exempt from exchange licensing, or treat Stage 1.4 WS4 as authorized.
- Claim any test, lint, type check, or migration passed without executing it after the final edit and observing its actual output.

## Do:
1. Follow **Strategy C (Hybrid)**: isolate internal research validation (`Phase 1`) from any separately licensed commercial external-display layer (`Phase 2`).
2. Confirm explicit owner authorization before initiating vendor contact (`2B Gate 1`), frontend exposure (`Track 2`), P0 hardening, or Stage 1.4 WS4.
3. Keep changes tightly scoped, use `quant-researcher` for financial/statistical validation and read-only `qa-security-engineer` for independent verification, and preserve exact file/command reporting.

---

# 11. ONE-PAGE EXECUTIVE SUMMARY

- **Project / Repo:** StockPile (`d:\Projects\StockPile`, branch `main`)
- **Operating Mode / Capital:** `PAPER` only, `INR 5,000` default capital; human-approved `PENDING` proposals only
- **Canonical Databases:** `stockpile_db` & `stockpile_test_db` both at **`33c8a72e4933 (head)`**, `30` tables (`29` domain + `alembic_version`), `10` PostgreSQL enums, **`0` domain rows**
- **Data / Epistemic Cap:** `L1_TECHNICAL` synthetic fixtures only (`data/` = `0` files, external providers disabled)
- **Completed & Accepted Scope:** Phase 0 (`0.1–0.7`), Phase 1 Stages `1.1`, `1.2`, `1.2.1`, `1.3`, `1.4 WS1–WS3`, and `Recommendation 2A` (vendor research + addendum + Strategy C decision memo)
- **Unapproved Scope:** `Stage 1.4 WS4`, `Stages 1.5–1.8`, `Recommendation 2B` (vendor contact/procurement), UI exposure, and P0 hardening
- **Latest Full Pytest Baseline (WS3 Report):** `248 passed in 482.43s` (`0` failed, `0` skipped); `quant-researcher` `GO`, `qa-security-engineer` `GO`
- **Read-Only Audit Checks (2026-12-02):** Backend+ML `mypy` `106` files clean; repo `ruff` `64` pre-existing Phase 0 items (`0` in Stage 1.3/1.4); frontend `tsc --noEmit` & `npm run lint` clean
- **Immediate Next Owner Gate:** Confirm Strategy C planning posture and authorize (a) written `Gate 1` exchange/vendor inquiries (`2B`), and/or (b) Stage 1.3 frontend exposure & P0 hardening specs.

**End of master handoff.**
