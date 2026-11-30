# STOCKPILE — MASTER PROJECT HANDOFF
**Project continuity document | Updated: 30 November 2026**

**Purpose:** Transfer the complete technical, architectural, operational, and decision-making context into a new ChatGPT conversation within the StockPile project. Treat this document as the primary continuity reference. Continue from the verified project state; do not restart the project or repeat completed work.

---

# 1. PROJECT IDENTITY

## 1.1 Product

**Name:** StockPile  
**Category:** Indian equity investment intelligence and quantitative research platform  
**Primary market:** NSE and BSE  
**Currency:** INR  
**Primary goal:** Build a serious, production-minded investment research platform that provides evidence-backed market intelligence, stock analysis, quantitative research, risk assessment, and portfolio insights.

StockPile is NOT simply a paper-trading application.

Its primary value is investment intelligence:
- Stock discovery and market scanning.
- Technical and fundamental analysis.
- Valuation and quantitative factor research.
- Corporate-action-aware historical data.
- Point-in-time financial statement analysis.
- Market regime analysis.
- Backtesting and strategy validation.
- Portfolio construction and risk intelligence.
- Explainable, evidence-backed investment suggestions.
- An AI research assistant grounded in verified StockPile data.

Paper trading is a supporting capability for validating strategies and investment decisions.

## 1.2 Product principles

Every recommendation or analytical result should communicate:
- What the system concludes.
- Why it reached that conclusion.
- Supporting evidence and data provenance.
- Data freshness and coverage.
- Confidence and uncertainty.
- Potential downside and relevant risks.
- Thesis invalidation conditions.
- Missing data and methodological limitations.

Never fabricate data, scores, confidence, or historical performance.

---

# 2. OWNER'S DEVELOPMENT ENVIRONMENT

## 2.1 Development setup

- Operating system: Windows.
- IDE/agent environment: Google Antigravity.
- Main coding agent: Gemini 4 Hydrogen.
- Project repository: `D:\Projects\StockPile`
- Git branch: `main`
- Last documented HEAD: `403dd87`
- Laptop: Lenovo LOQ 15ARP9.
- GPU: NVIDIA RTX 4050.

The user wants to maximize useful implementation output while minimizing AI token consumption.

## 2.2 Backend

- Python 3.11.9 in project `.venv`.
- FastAPI.
- Uvicorn.
- SQLAlchemy 2.x, asynchronous database operations.
- Alembic.
- PostgreSQL 18.6.
- Pydantic v2.
- pandas and NumPy.
- scikit-learn and XGBoost for ML research.

Python 3.13 is also available on PATH, but use the project's Python 3.11 virtual environment for existing backend verification.

Typical commands:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -q
.\.venv\Scripts\python.exe -m compileall -q backend ml tests
.\.venv\Scripts\ruff.exe check <changed-files>
.\.venv\Scripts\mypy.exe --explicit-package-bases backend/app
```

## 2.3 Frontend

- Node.js v22.13.1.
- npm 10.9.2.
- Next.js 15.
- TypeScript.
- Tailwind CSS.

Frontend checks:

```powershell
cd frontend
npx tsc --noEmit
npm run lint
npm test
npm run build
```

## 2.4 Database identity

Two canonical StockPile databases exist:

| Database | Role | Purpose |
|---|---|---|
| `stockpile_db` | `stockpile` | Main development database |
| `stockpile_test_db` | `stockpile` | Migration and automated test database |

PostgreSQL:
- Host: `localhost`
- Port: `5432`
- Service: `postgresql-x64-18`

**Both canonical databases are now at Alembic revision `58e28da1e0db (head)`.**

Other databases:
- `stockpile` — original database, must remain untouched.
- `munchly` — separate project database, must remain untouched.

Never request, print, or expose the user's database password. Never include `.env` contents in reports or prompts.

---

# 3. ANTIGRAVITY PROJECT CONFIGURATION

The repository already contains a comprehensive agent configuration. Do not recreate it.

## 3.1 Root instructions

- `AGENTS.md`
- `GEMINI.md`
- `CLAUDE.md`

## 3.2 Permanent rules

`.agents/rules/` contains:

1. `01-engineering-standards.md`
2. `02-financial-integrity.md`
3. `03-token-efficiency.md`
4. `04-security-and-reliability.md`

These rules are authoritative.

## 3.3 Domain skills

Existing on-demand skills cover:
- Quantitative finance.
- Indian market data.
- Technical analysis.
- Fundamental analysis.
- ML financial modeling.
- Backtesting validation.
- Portfolio risk.
- Financial UI.

Load only the skills relevant to the current task.

## 3.4 Specialist subagents

| Agent | Responsibility |
|---|---|
| `quant-researcher` | Financial methodology, factors, formulas |
| `ml-engineer` | Features, training, leakage and validation |
| `backend-architect` | Backend architecture, APIs, persistence |
| `qa-security-engineer` | Independent read-only QA, tests and security |

The QA agent must remain read-only. It must not modify implementation files.

## 3.5 Hooks and MCP

Existing hooks:
- PreToolUse checks block LIVE trading and catastrophic commands.
- PostToolUse checks Python syntax, Ruff, JSON, secrets, and targeted tests.

MCP configuration placeholders exist for Context7, PostgreSQL, GitHub, Playwright, and Sequential Thinking. They are disabled by default.

Do not spend tokens rebuilding the agent environment.

---

# 4. NON-NEGOTIABLE FINANCIAL AND ENGINEERING RULES

These rules apply to every future stage.

## 4.1 Trading restrictions

- `TRADING_MODE=PAPER`.
- Initial capital: INR 5,000.
- Live trading is prohibited.
- Leverage is disabled.
- Short selling is disabled.
- Derivatives are disabled.
- No real broker execution.

## 4.2 Risk defaults

| Risk parameter | Default |
|---|---:|
| Maximum risk per position | 0.5% |
| Maximum single-stock allocation | 20% |
| Maximum sector allocation | 35% |
| Maximum drawdown | 5% |
| Minimum cash reserve | 10% |
| Maximum data age | 2 trading days |
| Minimum average daily volume | 10,000 |

Preserve existing `RiskEngine` semantics and INR-unit handling. Do not weaken fail-closed risk gates.

## 4.3 Data-provider policy

No production data provider has been selected.

External market-data integrations remain disabled. Do not introduce Yahoo Finance, broker APIs, scraping, or other external feeds without explicit approval and a separate data-provider decision.

Available offline providers:
- `SyntheticResearchProvider`
- `LocalCSVDataProvider`

Synthetic and local-unverified data must remain explicitly labelled. Synthetic data may validate calculation invariants, but it must never be represented as actual market performance.

Production use requires verified source data, appropriate licensing, and provenance.

## 4.4 Point-in-time correctness

No look-ahead bias.

At a historical evaluation date, use only information available at that time:
- Prices.
- Corporate actions.
- Fundamental filings.
- Market capitalization and shares outstanding.
- Index membership.
- Features and market regimes.
- Portfolio positions and cash.

Do not use current constituents to reconstruct historical universes.

Do not use current share counts to fabricate historical market capitalization.

Do not use restated financial statements before their actual publication availability.

Do not use future corporate actions in historical calculations.

## 4.5 Financial arithmetic

- Use `Decimal` for money, prices, quantities, fees, and accounting calculations wherever the existing financial contracts require it.
- Preserve existing rounding conventions.
- Do not introduce binary floating-point accounting.
- Keep missing evidence distinct from genuine zero values.
- Never replace missing data with neutral scores without an explicit, justified methodology.
- Preserve provenance and timestamps.

## 4.6 Engineering discipline

- No destructive database operations without explicit approval.
- No resetting, truncating, or recreating existing databases.
- No unapproved migrations on the main database.
- Never commit `.env`.
- Never expose credentials.
- No unrelated refactoring.
- No unapproved dependency upgrades.
- Use bounded implementation tasks.
- Run tests and independent QA at meaningful milestones.

---

# 5. PROJECT ARCHITECTURE AND COMPLETED CAPABILITIES

## 5.1 Backend structure

Important areas include:

```text
backend/
  app/
    api/
    core/
    database/
      models/
    data/
      providers/
      ingestion/
      normalization/
      validation/
    engines/
      fundamental/
      technical/
      quant/
      risk/
      scoring/
      prediction/
    services/
    portfolio/
    backtesting/
  migrations/
    versions/
```

Other important directories:

```text
frontend/
ml/
tests/
docs/
.agents/
```

## 5.2 Phase 0 — Stabilisation and End-to-End Reliability

**Status: COMPLETE, independently QA-approved.**

### Stage 0.1 — Baseline and environment

- Repository and environment audit.
- Python and frontend environment setup.
- PostgreSQL preparation.
- Dependency verification.

### Stage 0.2 — Database and ingestion integrity

Migration:

`52711de87331`

- Initial ORM and database schema.
- 24 domain tables.
- Seven PostgreSQL enums.
- Ingestion loader and validator alignment.

### Stage 0.3 — Financial engine, risk, and ML correctness

Corrected:
- Fundamental missing-evidence semantics.
- Piotroski F-score and Altman Z'' calculations.
- Technical indicators and scoring.
- Quantitative factor calculations.
- Composite scoring.
- Risk engine alignment and hard gates.
- ML temporal leakage and validation methodology.

ML validation includes chronological splits, purged validation, and separate diagnostic versus production sample gates.

### Stage 0.4 — Canonical analysis contract

ADR-008.

- Pydantic `AnalysisResult`.
- Analysis adapters.
- DB-first analysis service.
- Analysis persistence and retrieval.
- Technical and fundamental API integration.

### Stage 0.5 — Paper trading and provider boundaries

Migration:

`2503e1eb9769`

- Default-off external provider boundary.
- Decimal accounting.
- Transactional paper execution.
- Row locking and idempotency.
- Portfolio, orders, trades and risk endpoints.
- Database-backed scanner.

### Stage 0.6 — Authentication and frontend integration

ADR-013.

- Argon2id password hashing.
- Legacy bcrypt verification and rehash.
- HttpOnly refresh cookies.
- Memory-only access tokens.
- Typed frontend API client.
- All seven main frontend screens wired to backend services.
- Evidence and missing-data presentation.

### Stage 0.7 — End-to-end acceptance

ADR-014.

- Live Uvicorn and Next.js runtime verification.
- Chromium workflows.
- Concurrent approval tests.
- Risk vetoes.
- IDOR isolation.
- Paper ledger reconciliation.
- Database zero-leak verification.

Reported final result: 147 backend tests and eight frontend tests passed.

Phase 0 is closed. Do not reopen completed work without a concrete defect or regression.

---

# 6. PHASE 1 — QUANTITATIVE RESEARCH AND INTELLIGENCE

The roadmap is:

`docs/PHASE1_ROADMAP.md`

Phase 1 has eight planned stages.

## 6.1 Stage 1.1 — Historical market data and survivorship-aware universe

**Status: COMPLETE and independently approved.**

Migration:

`4adebb6a26ed_stage11_historical_data_and_universe.py`

Implemented:
- Historical listing lifecycle.
- `ListingStatus`.
- Listing and delisting dates.
- Survivorship-aware eligibility.
- `IndexConstituent` effective intervals.
- PostgreSQL GiST exclusion constraint.
- Exact Decimal market data.
- OHLCV database constraints.
- `IngestionBatch`.
- SHA-256 deterministic batch identity.
- Offline synthetic and local CSV providers.
- Authenticated ingestion batch API.

ADR-015.

## 6.2 Stage 1.2 — Corporate actions and point-in-time fundamentals

**Status: COMPLETE and independently approved.**

Migration:

`58e28da1e0db_stage12_corporate_actions_and_.py`

Implemented:

### Corporate actions

Supported event types:
- `SPLIT`
- `BONUS`
- `DIVIDEND`
- `RIGHTS`
- `MERGER`
- `SYMBOL_CHANGE`

ORM:
- `CorporateAction`
- `CorporateActionType`

### Backward adjustment

The adjustment engine uses:

\[
F_t(\tau)=\prod_{\tau < e_a \leq t}\frac{1}{R_a}
\]

Implemented:
- Exact Decimal arithmetic.
- Raw OHLCV preservation.
- Backward split/bonus adjustment.
- Inverse volume adjustment.
- Adjusted turnover invariance.
- Separate `split_bonus_only` and `total_return` modes.
- Cash dividend payout computation separate from price adjustment.
- Fail-closed handling of unsupported `RIGHTS` and `MERGER` events.

### Market capitalization

Added `MarketCapHistory` and historical share-count tracking.

- Decimal INR market capitalization.
- No forward share-count backfill.
- Explicit provenance.

### Fundamental filing lineage

Extended `Fundamental` with:
- `filing_revision`
- `is_consolidated`
- `is_restated`
- `is_synthetic`
- `published_at`
- `retrieved_at`
- Additional balance-sheet and cash-flow fields.

Added non-overwriting filing revisions and unique index semantics for annual and quarterly filing identities.

Point-in-time publication handling:
- 15:30 IST cutoff.
- Next-session availability for post-market and non-trading-day filings.
- Standalone and consolidated filings kept separate.
- Missing publication timestamps excluded by default.
- Synthetic filings excluded by default.
- Genuine zero remains distinct from missing.

ADR-016.

## 6.3 Stage 1.2.1 — Final defensive hardening

**Status: COMPLETE, verified and independently QA-approved.**

This stage resolved the three outstanding LOW findings from Stage 1.2.

### Fix 1: Adjustment input validation

`backend/app/data/normalization/adjuster.py`

- Reject duplicate/conflicting actions.
- Reject mixed-symbol and inconsistent identity batches.
- Check action identity against the price series.
- Validate all actions before factor computation.
- Preserve valid single-instrument inputs.

### Fix 2: Provenance consistency

Files:
- `corporate_actions.py`
- `market_cap.py`

Added `assert_matching_provenance`.

Identical numeric/date payloads with conflicting synthetic, local-unverified, or official-feed provenance now raise a provenance conflict instead of silently skipping ingestion.

### Fix 3: PIT warning propagation

`backend/app/services/analysis_service.py`

Added `_load_db_quant_universe_with_warnings`.

Propagates relevant warnings through:
- `AnalysisBundle.warnings`.
- Response warning fields.
- Persisted analysis evidence.

Preserves default exclusions and quantitative score calculations.

### Regression tests

Added three test methods under:

`tests/test_stage12_corporate_actions_and_fundamentals.py`

### Documentation

Created:

`docs/PHASE1_STAGE_1_2_1_REPORT.md`

Updated:
- `docs/PHASE1_STAGE_1_2_REPORT.md`
- `docs/PROJECT_STATE.md`
- `docs/TODO.md`

Reviewed `docs/DECISIONS.md`; ADR-016 remains sufficient, so no new ADR was necessary.

---

# 7. CURRENT VERIFIED DATABASE STATE

**Both StockPile databases are at `58e28da1e0db (head)`.**

## 7.1 Main database

`stockpile_db`

Migration:

`4adebb6a26ed -> 58e28da1e0db`

Before migration:
- Target identity verified.
- Fresh backup created and validated.
- No reset, truncation, recreation, or downgrade.

Backup:

```text
C:\Users\lenovo\.gemini\antigravity\brain\6df8a704-a826-4242-8fac-9193394316ca\scratch\stockpile_db_4adebb6a26ed.dump
```

- 92,360 bytes.
- PGDMP archive.
- 241 TOC entries verified using `pg_restore --list`.

After migration:
- 29 total tables.
- 28 domain tables.
- Nine PostgreSQL enum types.
- Stage 1.2 unique indexes and CHECK constraints verified.
- Zero domain rows, matching the prior empty state.
- `alembic current = 58e28da1e0db (head)`.
- `alembic check` clean.

## 7.2 Test database

`stockpile_test_db`

- 29 total tables.
- 28 domain tables.
- `58e28da1e0db (head)`.
- Alembic check clean.
- Zero leaked domain rows.

## 7.3 Isolation

The original `stockpile` and `munchly` databases remain untouched.

Do not modify them.

---

# 8. FINAL STAGE 1.2.1 VERIFICATION

The latest reported verification:

| Check | Result |
|---|---|
| Stage 1.2/1.2.1 targeted tests | 14 passed |
| Full backend suite | 173 passed |
| QA backend re-run | 173 passed |
| Ruff on changed files | All checks passed |
| Mypy on changed backend modules | No issues in 4 files |
| Full backend mypy | No issues in 80 files |
| Compileall | Passed |
| `stockpile_db` migration | Verified |
| `stockpile_test_db` migration | Verified |
| Alembic schema drift | None |
| Independent QA | APPROVED |

Independent QA verified:
- Zero Critical findings.
- Zero High findings.
- Zero Medium findings.
- PAPER mode.
- INR 5,000 initial capital.
- External provider fallback disabled.
- Live trading restrictions intact.
- Backtesting implementation still placeholder-only.

## Remaining LOW observations

1. `adjuster.py`: `_df_cell_clean` / `_norm_optional_str` handles Python float NaN, but may not correctly normalize `pd.NA` from pandas nullable extension dtypes.
2. `analysis_service.py`: On the fewer-than-two-instruments early return, excluded-legacy-peer warnings are forwarded, but non-standard `other_warnings` may be omitted.

These are documented in the Stage 1.2.1 report. They do not currently block Stage 1.3.

## Remaining INFO observations

- `yfinance_enabled=True` exists in `.env`/config, but external fallback remains disabled and the provider permission gate remains false.
- Existing backtesting package/API placeholders predate Stage 1.3.
- Two existing mypy annotation-unchecked notes in `registry.py`.
- A pytest-asyncio loop-scope deprecation warning.
- 65 pre-existing Ruff findings in untouched Phase 0 files.
- Docker CLI/daemon unavailable on this Windows machine, so Docker build/boot is unverified.

Do not expand Stage 1.3 into unrelated cleanup of these items.

---

# 9. AUTHORIZED NEXT WORK — PHASE 1 STAGE 1.3

**Stage 1.3 is now authorized.**

Name:

**Chronological Next-Open Backtesting Engine & Indian Trading-Cost Simulation**

The next task is to build a trustworthy, reproducible historical backtesting engine on top of the completed Stages 1.1, 1.2 and 1.2.1.

The implementation must be research-grade rather than a superficial simulation.

## 9.1 Main objectives

1. Chronological next-open execution.
2. Indian equity trading costs and slippage.
3. Corporate-action-aware position and cash replay.
4. User-owned backtest persistence.
5. Unified existing RiskEngine metrics.
6. Reproducible and auditable results.
7. Strict no-look-ahead validation.

## 9.2 Suggested module boundaries

The roadmap identifies:

`backend/app/backtesting/`

Inspect the existing placeholder modules before deciding the final design. Do not overwrite existing work without reviewing it.

Potential components:

- Backtest configuration and request contracts.
- Historical data loader.
- Point-in-time universe resolver.
- Strategy interface.
- Signal generation interface.
- Chronological event loop.
- Next-open execution simulator.
- Trading-cost calculator.
- Slippage model.
- Corporate-action event processor.
- Portfolio and cash ledger.
- Backtest metrics.
- Persistence service.
- API routes and schemas.
- Regression and acceptance tests.

The exact module layout must be derived from the current repository, not invented in advance.

## 9.3 Execution timing

The engine must separate signal time from execution time.

A signal generated using information available at session \(t\)'s close must not execute at that same close.

The default model should be:

- Evaluate information available at session \(t\).
- Generate the signal after the relevant information cutoff.
- Execute at the next eligible trading session's open, \(t+1\).
- Apply execution costs and slippage.
- Update cash, holdings, and ledger.
- Revalue the portfolio using only valid market observations.

Missing next-session data must not silently become a same-day fill or a fabricated price.

Explicitly document how the engine treats:
- Market holidays.
- Suspensions.
- Delistings.
- Trading halts and price limits.
- Missing OHLCV.
- Insufficient liquidity.
- Corporate actions between signal and execution.
- Unfilled orders.
- Partial fills, if supported.

## 9.4 Indian trading costs

Create a versioned `IndianTradingCosts` methodology.

Review the existing fee and statutory charge calculations from the Stage 0.5 paper broker rather than duplicating or contradicting them.

Consider applicable cost components, including:
- Brokerage.
- STT.
- Exchange transaction charges.
- SEBI charges.
- GST.
- Stamp duty.
- Other applicable statutory charges.

Do not guess current rates or silently hardcode unsupported assumptions.

The exact cost schedule must be explicitly versioned and documented. Use a deterministic configuration with clear assumptions and tests.

If a rate is not verified, mark it as a configurable assumption and do not claim exact real-world costs.

Use Decimal accounting and preserve existing fee precision and rounding conventions.

## 9.5 Slippage

Implement a transparent, deterministic slippage model.

Possible inputs:
- Trade direction.
- Order quantity.
- Available market volume.
- Price.
- Liquidity or ADV.
- Configured slippage assumptions.

Do not use future volume or future prices to estimate execution at the next open.

If the historical data does not support a reliable fill, fail closed or record the order as unfilled according to the documented policy.

## 9.6 Corporate-action replay

Integrate Stage 1.2 corporate-action functionality.

- Handle split and bonus share changes.
- Handle cash dividends as cash credits under the documented payout convention.
- Preserve raw price history.
- Do not double-count adjusted prices and corporate-action ledger entries.
- Fail closed on unsupported RIGHTS and MERGER events.
- Handle symbol changes only with explicit, verified identity mapping.

Keep historical portfolio quantities and cash economically consistent.

## 9.7 Persistence and ownership

Implement user-owned persistence using the existing authentication and IDOR protections.

The roadmap calls for:
- `BacktestRun`
- `BacktestTrade`

Inspect existing models and placeholders first.

Potentially useful persisted fields include:
- User ID.
- Strategy/configuration.
- Start and end dates.
- Initial capital.
- Execution assumptions.
- Cost-model version.
- Slippage-model version.
- Corporate-action methodology version.
- Data provenance and batch identifiers.
- Run status.
- Performance metrics.
- Warnings and limitations.
- Creation and completion timestamps.

Do not persist a misleading successful result when the run failed or was incomplete.

Enforce user ownership on all read, update, and delete operations. Test IDOR isolation.

Use an appropriately scoped Alembic migration. Apply it to `stockpile_test_db` first. Do not apply the Stage 1.3 migration to `stockpile_db` without a separate explicit authorization after implementation and QA.

## 9.8 Risk and performance metrics

Reuse the existing Stage 0.3 `RiskEngine` wherever applicable.

Potential metrics:
- Total return.
- CAGR.
- Volatility.
- Sharpe ratio.
- Sortino ratio.
- Maximum drawdown.
- VaR.
- CVaR.
- Beta, when a valid benchmark series exists.
- Win rate.
- Average win/loss.
- Profit factor.
- Turnover.
- Exposure.
- Transaction costs.
- Cash percentage.

Every metric must have a clear mathematical definition, input requirements, annualization convention, and missing-data behavior.

Do not manufacture a benchmark or risk-free rate.

Keep metrics distinct from recommendation scores.

## 9.9 Backtesting validation

Test:
- Next-open execution timing.
- No same-close fills.
- No future data access.
- Listing and delisting eligibility.
- Historical index membership.
- Split and bonus replay.
- Dividend cash credits.
- Unsupported corporate actions.
- Trading-cost calculations.
- Slippage.
- Insufficient liquidity.
- Missing prices.
- Cash and position reconciliation.
- Decimal precision.
- Portfolio drawdown.
- RiskEngine integration.
- Run persistence.
- User ownership and IDOR.
- Failed and cancelled runs.
- Deterministic reproducibility.

Use synthetic fixtures only for invariant testing and clearly label them.

Do not present synthetic returns as actual strategy performance.

---

# 10. RECOMMENDED EXECUTION ORDER FOR STAGE 1.3

Do not ask Gemini to implement the entire backtesting system in one uncontrolled operation.

Use bounded workstreams.

### Workstream 1 — Read-only architecture and methodology design

- Read current `PROJECT_STATE.md`, `TODO.md`, `DECISIONS.md`, `PHASE1_ROADMAP.md`.
- Inspect Stage 1.1/1.2 data contracts.
- Inspect Stage 0.5 trading-cost and paper-broker implementation.
- Inspect `RiskEngine`.
- Inspect existing `backend/app/backtesting/` placeholders.
- Inspect existing backtest API stubs.
- Inspect authentication and ownership patterns.
- Produce a detailed Stage 1.3 design and list required migration changes.
- Do not modify implementation files yet.

### Workstream 2 — Financial methodology review

Use `quant-researcher` to independently review:
- Signal and execution timing.
- Next-open assumptions.
- Cost methodology.
- Slippage.
- Corporate-action replay.
- Portfolio accounting.
- Metric definitions.

Resolve methodology issues before coding.

### Workstream 3 — Core backtesting engine

Implement the deterministic chronological engine and unit tests.

Do not mix API, frontend, and engine implementation into one giant task.

### Workstream 4 — Persistence and API integration

Add the minimum required database migration, ownership enforcement, service layer, API schemas, and endpoints.

Test migration upgrade/downgrade/upgrade on `stockpile_test_db`.

### Workstream 5 — Full integration and verification

Run:
- Targeted backtesting tests.
- Full backend tests.
- Ruff on changed files.
- Mypy.
- Compileall.
- Alembic checks.
- Database zero-leak checks.
- Deterministic replay tests.
- Independent read-only QA.

### Workstream 6 — Documentation and stage closure

Create:

`docs/PHASE1_STAGE_1_3_REPORT.md`

Update:
- `docs/PROJECT_STATE.md`
- `docs/TODO.md`
- `docs/DECISIONS.md` only for genuinely new durable decisions.

Stop at Stage 1.3. Do not automatically start Stage 1.4.

---

# 11. REMAINING PHASE 1 ROADMAP

| Stage | Scope | Status |
|---|---|---|
| 1.1 | Historical data and survivorship-aware universe | Complete |
| 1.2 | Corporate actions and PIT fundamentals | Complete |
| 1.2.1 | Defensive hardening and main DB migration | Complete |
| 1.3 | Chronological backtesting and Indian trading costs | **Authorized next** |
| 1.4 | Cross-sectional factor research | Not authorized |
| 1.5 | Historical market-regime detection | Not authorized |
| 1.6 | Multi-stock ML panel and model registry | Not authorized |
| 1.7 | Constrained portfolio optimization | Not authorized |
| 1.8 | DB-grounded AI research assistant | Not authorized |

Do not skip stages or begin several stages concurrently.

---

# 12. FUTURE PHASE 1 STAGES — EXPECTED SCOPE

## Stage 1.4 — Cross-sectional factor research

- Rank IC.
- ICIR.
- Newey-West t-statistics.
- Quintile spreads.
- Turnover.
- Point-in-time factor construction.
- Factor persistence and research reporting.

## Stage 1.5 — Market regimes

- Causal historical regime series.
- Regime persistence.
- Static versus regime-dependent factor weights.
- Walk-forward ablation.
- No future information in regime labels.

## Stage 1.6 — Multi-stock ML

- Multi-stock training panels.
- Point-in-time feature construction.
- Purged walk-forward validation.
- Calibration.
- SHAP explainability.
- PostgreSQL model registry.
- Explicit promotion gates.

Do not populate `ml_score` until a model has passed the agreed production validation gates using appropriate real, licensed data.

## Stage 1.7 — Portfolio optimization

- Shrinkage covariance.
- Constrained optimization.
- Risk budgets.
- Whole-share constraints.
- Cash and liquidity constraints.
- Batch `PENDING` TradeProposal staging.
- RiskEngine revalidation.

## Stage 1.8 — AI research assistant

- Read-only DB-grounded assistant.
- Evidence-backed answers.
- Explainability UI.
- Data provenance.
- Synthetic-data watermarks.
- No invented market information.

---

# 13. PRODUCTION HARDENING — DEFERRED P3

The following remain outside the immediate Stage 1.3 scope:

- Restrict CORS origins through environment configuration.
- API and authentication rate limiting.
- Docker Compose frontend command/volume alignment.
- `.dockerignore`.
- Docker health checks.
- Docker build and boot verification on a Docker-enabled host.
- Long-running paper-trading soak tests.
- Monitoring and alerting.
- Official NSE/BSE data licensing and provider selection.
- Regulatory and legal review before public/commercial investment-advice functionality or any live trading consideration.

Do not let these deferred tasks derail the authorized Stage 1.3 research-engine work.

---

# 14. DOCUMENTS THAT MUST BE TREATED AS AUTHORITATIVE

Repository documentation:

- `AGENTS.md`
- `GEMINI.md`
- `CLAUDE.md`
- `.agents/rules/`
- `docs/PROJECT_STATE.md`
- `docs/ARCHITECTURE.md`
- `docs/DECISIONS.md`
- `docs/TODO.md`
- `docs/FINANCIAL_METHODOLOGY.md`
- `docs/RISK_POLICY.md`
- `docs/PHASE0_BASELINE.md`
- `docs/PHASE0_STAGE_0_2_REPORT.md`
- `docs/PHASE0_STAGE_0_3_REPORT.md`
- `docs/PHASE0_STAGE_0_4_REPORT.md`
- `docs/PHASE0_STAGE_0_5_REPORT.md`
- `docs/PHASE0_STAGE_0_6_REPORT.md`
- `docs/PHASE0_STAGE_0_7_REPORT.md`
- `docs/PHASE1_ROADMAP.md`
- `docs/PHASE1_STAGE_1_1_REPORT.md`
- `docs/PHASE1_STAGE_1_2_REPORT.md`
- `docs/PHASE1_STAGE_1_2_1_REPORT.md`

Use the actual repository documents when a question depends on implementation details. This handoff summarizes them but does not replace the source files.

---

# 15. HOW THE NEW CHATGPT CONVERSATION SHOULD WORK

The new conversation should behave as a continuation of the existing technical project, not as a new project kickoff.

## Do not:

- Re-explain the entire project to the user.
- Rebuild Antigravity instructions.
- Repeat Phase 0 audits.
- Reinstall already configured dependencies.
- Recreate PostgreSQL databases.
- Ask for credentials.
- Start Stage 1.4.
- Integrate live market data.
- Make broad speculative refactors.
- Claim code, tests, or migrations were verified without evidence.

## Do:

1. Treat Stage 1.2.1 as complete.
2. Treat both canonical databases as being at `58e28da1e0db`.
3. Treat Stage 1.3 as the authorized next stage.
4. Begin with a bounded read-only inspection of the existing backtesting architecture.
5. Use the existing methodology, ORM contracts, data provenance, calendar, and risk engine.
6. Have `quant-researcher` review important financial methodology.
7. Implement in small, independently verifiable workstreams.
8. Use `qa-security-engineer` for read-only independent audits.
9. Keep the user informed with clear GO/NO-GO decisions.
10. End Stage 1.3 with a complete evidence-based report.

## Token efficiency requirements

The user wants high implementation value per token.

- Ask Gemini to read only the relevant files and documentation.
- Reuse existing project context.
- Avoid asking it to dump entire repositories.
- Give precise file boundaries and acceptance criteria.
- Avoid repeated generic audits.
- Do not run multiple agents over the same broad task unnecessarily.
- Prefer one well-scoped implementation prompt at a time.
- Have each task report exact changed files, commands, outputs, and unresolved issues.
- Never accept unsupported completion claims.

---

# 16. IMMEDIATE FIRST TASK IN THE NEW CONVERSATION

Start by preparing a precise Antigravity prompt for **Stage 1.3 Workstream 1 — Read-only Backtesting Architecture and Methodology Audit**.

The first task must:

- Read the repository instructions.
- Read the Stage 1.3 roadmap section.
- Inspect current backtesting placeholders and API stubs.
- Inspect `PaperTradingService` and Stage 0.5 fee calculations.
- Inspect `RiskEngine`.
- Inspect Stage 1.1 historical data and Stage 1.2 corporate-action contracts.
- Inspect `IndianMarketCalendar`.
- Inspect user authentication and IDOR ownership patterns.
- Identify existing reusable components.
- Identify required new models, services, API routes, and migration changes.
- Produce an implementation design with a dependency order.
- Define execution timing, accounting, costs, slippage, corporate-action replay, metrics, and test strategy.
- Identify any assumptions that require explicit decisions.
- Have `quant-researcher` review the financial methodology.
- Do not modify code, migrations, database schemas, or configuration.
- Do not run destructive commands.
- Stop and present the design for review before implementation.

**The desired output is a detailed, bounded Stage 1.3 technical design—not a code implementation.**

After reviewing that design, proceed with the core engine implementation as a separate task.

---

# 17. CURRENT PROJECT STATUS — ONE-PAGE SUMMARY

**Project:** StockPile  
**Repository:** `D:\Projects\StockPile`  
**Branch:** `main`  
**Last documented HEAD:** `403dd87`  
**Operating mode:** PAPER  
**Initial capital:** INR 5,000  
**Canonical databases:** Both at `58e28da1e0db (head)`  
**Phase 0:** Complete  
**Phase 1.1:** Complete  
**Phase 1.2:** Complete  
**Phase 1.2.1:** Complete and independently QA-approved  
**Latest backend suite:** 173 passed  
**Latest full backend mypy:** 80 source files, no issues  
**Latest changed-file Ruff:** All checks passed  
**External providers:** Disabled  
**Live trading:** Prohibited  
**Next authorized work:** Phase 1 Stage 1.3 — Chronological Backtesting Engine & Indian Trading-Cost Simulation  
**Next immediate action:** Read-only Stage 1.3 architecture and methodology design  
**Do not start:** Stage 1.4 or any later stage without separate authorization.

**End of master handoff.**