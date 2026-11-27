# STOCKPILE — MASTER PROJECT HANDOFF
## Complete Project Context, Engineering History, Agent Responsibilities & Continuation Instructions

**Project:** StockPile  
**Repository:** `D:\Projects\StockPile`  
**Primary development environment:** Antigravity IDE  
**Primary coding agent:** Gemini 4 Hydrogen  
**Python:** 3.11.9  
**PostgreSQL:** 18.6  
**Frontend:** Next.js 15 + TypeScript  
**Backend:** FastAPI + SQLAlchemy  
**Current completed milestone:** Phase 0 — Stage 0.2  
**Next milestone:** Stage 0.3 — Engine & ML Financial Correctness  
**Trading mode:** PAPER only  
**Initial paper capital:** ₹5,000 INR

---

# 1. INSTRUCTIONS FOR THIS NEW CONVERSATION

You are continuing an existing software engineering project. This is NOT a new project and must not be treated as one.

The previous Antigravity conversation has already completed substantial repository analysis, environment preparation, database provisioning, ORM corrections, initial migrations, and ingestion testing.

Your first responsibility is to understand the existing project state and continue without repeating completed work.

## Mandatory startup procedure

Before making any changes:

1. Read the following project instructions:
   - `AGENTS.md`
   - `GEMINI.md`
   - `CLAUDE.md`
   - `.agents/rules/`
   - Relevant `.agents/skills/`
   - Relevant `.agents/agents/`
2. Read:
   - `docs/PROJECT_STATE.md`
   - `docs/ARCHITECTURE.md`
   - `docs/DECISIONS.md`
   - `docs/TODO.md`
   - `docs/FINANCIAL_METHODOLOGY.md`
   - `docs/RISK_POLICY.md`
   - `docs/PHASE0_BASELINE.md`
   - `docs/PHASE0_STAGE_0_2_REPORT.md`
3. Inspect the current Git branch, HEAD, working tree, and uncommitted changes.
4. Inspect the actual current implementations of relevant modules before relying on historical bug reports.
5. Confirm the current Alembic revision in both StockPile databases.
6. Compare the current repository against the Stage 0.2 completion report.

Do not repeat the Stage 0.1 baseline audit or Stage 0.2 implementation.

If a previous issue has already been fixed, acknowledge the fix rather than implementing it again.

If the repository differs from this handoff, the actual repository and current database state take precedence. Explain any discrepancy.

Do not make changes during this initial review.

After completing the review, provide a concise continuation assessment and wait for authorization to begin Stage 0.3.

---

# 2. PRODUCT VISION — WHAT STOCKPILE IS

StockPile is an Indian equity investment intelligence and research platform focused on NSE and BSE listed companies.

It is intended to become a comprehensive investment research and decision-support system, not merely a stock screener or paper-trading application.

Its purpose is to:

- Collect and normalize reliable Indian financial-market information.
- Analyze listed companies using fundamental and technical methods.
- Identify investment opportunities and risks.
- Understand sector and macroeconomic conditions.
- Detect market regimes.
- Evaluate valuations and financial health.
- Generate explainable, evidence-backed investment suggestions.
- Estimate confidence and downside risk.
- Explain why a stock is attractive or unattractive.
- Track the performance of research signals.
- Support portfolio construction and risk management.
- Validate strategies through historical backtesting.
- Eventually provide an AI research assistant grounded in verified StockPile data.

## Intended modules

1. Market Intelligence
2. Stock Discovery and Scanner
3. Fundamental Intelligence
4. Technical Intelligence
5. Quantitative Research
6. Company Valuation
7. News and Event Intelligence
8. Sector Intelligence
9. Macroeconomic Intelligence
10. Market Regime Detection
11. ML-based predictions, subject to rigorous validation
12. Investment Decision and Recommendation Engine
13. Portfolio Intelligence
14. Risk Intelligence
15. Backtesting and Strategy Validation
16. AI Research Assistant

Paper trading is a supporting capability used to evaluate investment strategies. It is not the primary identity of the product.

## Product philosophy

Every investment suggestion should eventually contain:

- Decision and recommendation.
- Supporting evidence.
- Fundamental and technical reasoning.
- Valuation context.
- Risk assessment.
- Confidence level.
- Potential downside.
- Relevant market and sector context.
- Data freshness and coverage.
- Thesis invalidation conditions.
- Explanation of limitations and missing information.

Never present a model prediction as a guaranteed return.

---

# 3. PROJECT CONSTRAINTS AND NON-NEGOTIABLE RULES

## Financial safety

- Default trading mode: PAPER.
- Initial capital: ₹5,000.
- LIVE trading is prohibited.
- No actual broker execution.
- No leverage.
- No short selling.
- No fabricated market data.
- Never treat synthetic fixtures as real financial observations.
- Missing financial values must not be silently replaced with optimistic defaults.
- Financial calculations must be explainable and reproducible.
- Every financial metric must have a defined methodology.
- Avoid look-ahead bias and survivorship bias.
- Backtests must account for transaction costs, corporate actions, and realistic execution assumptions.

Existing risk configuration defaults:

| Parameter | Default |
|---|---:|
| Maximum risk per position | 0.5% |
| Maximum single-stock exposure | 20% |
| Maximum sector exposure | 35% |
| Maximum portfolio drawdown | 5% |
| Minimum cash reserve | 10% |
| Leverage | Disabled |
| Short selling | Disabled |

## Data-provider constraints

No production market-data provider has been selected yet.

Do not integrate a new production provider or assume that Yahoo Finance is an approved production data source.

Use deterministic synthetic fixtures or clearly labelled sample datasets until the user supplies provider documentation, API credentials, sample responses, historical datasets, and applicable data licences.

Do not purchase, subscribe to, or activate any paid data service.

## Token efficiency

The user wants maximum useful coding output per token.

Therefore:

- Avoid repeating completed audits.
- Read existing project documentation instead of asking the user to repeat information.
- Use narrow, bounded implementation tasks.
- Use specialist agents only when they add meaningful value.
- Avoid unnecessary full-repository scans.
- Avoid dumping entire files into context.
- Prefer targeted diffs.
- Avoid speculative refactoring.
- Do not modify unrelated modules.
- Do not rewrite working code merely for stylistic preference.
- Do not upgrade frameworks or dependencies without justification.
- Run focused tests during implementation and the complete suite at milestone completion.
- Maintain project documentation incrementally.
- Produce concise reports with exact file names, test results, and unresolved issues.

---

# 4. TECHNOLOGY STACK

## Backend

- Python 3.11.9
- FastAPI
- Uvicorn
- Pydantic v2
- Pydantic Settings
- SQLAlchemy
- Alembic
- PostgreSQL 18
- asyncpg
- psycopg2
- Pandas
- NumPy
- SciPy
- scikit-learn
- XGBoost (optional ML dependency)
- HTTPX / aiohttp
- APScheduler
- structlog

## Frontend

- Next.js 15
- React
- TypeScript
- Existing dark financial-terminal-style UI.

## Quantitative and ML stack

- Pandas / NumPy
- scikit-learn
- XGBoost
- Optional LightGBM
- SHAP
- Optuna
- PyPortfolioOpt
- CVXPY
- PyTorch
- Transformers

Optional ML packages are isolated in `backend/requirements-ml.txt`; do not install all of them into the core environment unnecessarily.

## Infrastructure

- PostgreSQL for persistent storage.
- Alembic for migrations.
- FastAPI backend.
- Next.js frontend.
- Docker configuration exists but had previously identified issues.
- Redis was not yet wired into the baseline architecture.

---

# 5. ANTIGRAVITY CONFIGURATION ALREADY INSTALLED

The project has a custom Antigravity engineering environment. Do not regenerate or replace it without a concrete reason.

## Root instructions

- `AGENTS.md`
- `GEMINI.md`
- `CLAUDE.md`

These establish shared engineering, financial-integrity, security, and token-efficiency expectations.

## Always-on rules

Located in `.agents/rules/`:

1. `01-engineering-standards.md`
2. `02-financial-integrity.md`
3. `03-token-efficiency.md`
4. `04-security-and-reliability.md`

## On-demand skills

Eight specialist skills were installed, including:

- Quantitative Finance
- Indian Market Data
- Technical Analysis
- Fundamental Analysis
- ML Financial Modeling
- Backtesting Validation
- Portfolio Risk
- Financial UI

Use the relevant skill when working on its corresponding domain. Do not load every skill for every task.

## Configured specialist subagents

Four subagents were installed:

| Agent | Intended responsibility |
|---|---|
| `quant-researcher` | Quantitative methods, financial formulas, factor models, statistical validation |
| `ml-engineer` | ML features, training pipelines, leakage prevention, model validation |
| `backend-architect` | Backend architecture, ORM, database, API and integration design |
| `qa-security-engineer` | Read-only QA inspection, test execution, security and reliability verification |

These are configured specialist agents. Do not assume every agent was invoked in the previous conversation. Use them selectively for future work.

QA/security agent should retain its read/run inspection-only responsibility.

## Hooks

Configured hooks include:

- PreToolUse: safety guard blocking LIVE trading and catastrophic commands.
- PostToolUse: Python syntax, Ruff, JSON and secret checks.
- Targeted test execution.

Preserve these protections.

## MCP configuration

`.agents/mcp_config.json` contains templates for:

- Context7
- PostgreSQL
- GitHub
- Playwright
- Sequential Thinking

These were configured disabled by default. Do not enable unrelated integrations without a clear need.

## Documentation files

The project has:

- `docs/PROJECT_STATE.md`
- `docs/ARCHITECTURE.md`
- `docs/DECISIONS.md`
- `docs/TODO.md`
- `docs/FINANCIAL_METHODOLOGY.md`
- `docs/RISK_POLICY.md`
- `docs/PHASE0_BASELINE.md`
- `docs/PHASE0_STAGE_0_2_REPORT.md`

These files should remain the project's persistent source of truth.

---

# 6. PHASE 0 — STAGE 0.1: BASELINE AUDIT COMPLETED

The original repository was audited before implementation work.

## Original repository state

- Project directory: `D:\Projects\StockPile`
- Git branch at baseline: `main`
- Baseline HEAD: `403dd87`
- Baseline tracked files: 103
- Python files: 75 at the initial audit
- Python source: approximately 8,763 lines
- TSX files: 9
- TypeScript files: 1
- Total source: approximately 11,353 lines
- Initial baseline test suite: 73 passed.
- Python compilation: all initial Python files compiled successfully.

The original application still had ArthNex AI branding in some source files and documentation. The project was subsequently renamed StockPile.

Do not rewrite historical Git commit messages.

## Original application architecture

The baseline contained:

- FastAPI backend with approximately 10 routers.
- SQLAlchemy models and PostgreSQL configuration.
- Technical and fundamental analysis engines.
- Composite scoring.
- Quantitative factor models.
- Portfolio and risk calculations.
- ML feature engineering and training code.
- Paper trading components.
- Next.js financial dashboard with seven pages.

## Major bugs identified in Stage 0.1

These were the original findings. Some have since been resolved; verify current code before attempting fixes.

### A. API and analysis integration

1. Analysis API called nonexistent TechnicalAnalyzer methods or attributes.
2. Fundamental router passed the wrong data structure to the analyzer.
3. Fundamental API read incorrect result fields.
4. Evidence objects did not match frontend string expectations.
5. API routers were not comprehensively tested.

### B. ORM and ingestion

1. Instrument loader used invalid enum values.
2. Instrument loader supplied a nonexistent `series` field.
3. Fake ISIN values violated database field constraints.
4. Price loader used `trade_date` instead of the ORM's `trading_date`.
5. DailyReturn constructor fields did not match its ORM model.
6. Index loader used incorrect ORM field names.

### C. Financial calculation problems

1. FundamentalAnalyzer could raise `UnboundLocalError` for EPS-only records.
2. Piotroski score returned 1 for empty inputs due to an unconditional default point.
3. Piotroski substitutions and defaults could overstate financial strength.
4. Supertrend initial direction was inverted.
5. TechnicalScorer used incompatible score keys.
6. Cross-sectional momentum expected cumulative price-index data despite a returns-oriented interface.

### D. Risk engine problems

1. Portfolio weights were sorted independently of corresponding return columns.
2. Cash was read from `holdings[0]`.
3. Empty holdings resulted in incorrect cash and portfolio values.
4. Zero average daily volume bypassed the liquidity gate.
5. Several portfolio-risk calculations needed independent known-answer tests.

A documented reproduction showed annualized volatility around 0.008 instead of approximately 0.79 for a portfolio with 1% zero-volatility allocation and 99% high-volatility allocation.

### E. ML correctness problems

1. Model calibration used the test set, causing data leakage.
2. Evaluation reused test data used for calibration.
3. A 400-row dataset could lose all training samples because the 252-day momentum feature removed too many rows.
4. No trained production-quality models existed.

### F. Paper trading and transaction integrity

1. PaperBroker was in-memory only.
2. Approval routes did not properly revalidate risk.
3. Paper orders and trades were not reliably persisted.
4. Portfolio cash and holdings were not consistently updated.
5. Audit logs were incomplete.
6. PaperBroker used zero brokerage while the separate IndianTradingCosts model defaulted to ₹20.
7. STT treatment required reconciliation.
8. Trade ORM lacked `sebi_fee` at baseline; this was fixed in Stage 0.2.

### G. Docker and frontend

1. Docker backend import path was inconsistent.
2. Frontend Dockerfile referenced an empty/untracked public directory.
3. README database service naming differed from Docker Compose.
4. Frontend had no proper JWT authentication wiring.
5. Scanner API method/path mismatches existed.
6. Several portfolio, risk and approval screens were static.
7. Frontend type checking had two existing errors in `market-scanner/page.tsx`.
8. ESLint configuration was not initialized.

### H. Incomplete features

- AI/RAG assistant
- Backtesting execution loop
- Scheduler integration
- Prediction runtime
- Repository/normalization layers
- Complete API/frontend wiring

## Stage 0.1 result

The baseline audit was completed and documented in `docs/PHASE0_BASELINE.md`.

No application engines or database schemas were modified during that initial audit.

---

# 7. ENVIRONMENT PREPARATION COMPLETED

## Python

Created an isolated virtual environment:

`.venv`

Python version:

`3.11.9`

The original `backend/requirements.txt` contained 44 packages. A pinned `pandas-ta==0.3.14b1` dependency could not be installed on Python 3.11 and was not used by repository code.

Dependency restructuring was completed without changing existing pins unnecessarily.

### Dependency files

- `backend/requirements.txt`: core runtime dependencies.
- `backend/requirements-dev.txt`: core requirements plus testing, Ruff, mypy and development utilities.
- `backend/requirements-ml.txt`: optional ML/NLP/optimization packages.

Added:

`email-validator==2.2.0`

This resolves the Pydantic `EmailStr` import requirement while preserving the existing Pydantic version.

### Verification

- Core and development installation succeeded.
- API schemas and FastAPI application imports succeeded after adding email-validator.
- Original tests passed.
- All Python files compiled.
- Optional ML dependencies were resolved in a dry run on Python 3.11.
- A disposable Python 3.11 environment verified joblib and trainer imports with scikit-learn and XGBoost.

Optional packages include XGBoost, LightGBM, SHAP, Optuna, PyPortfolioOpt, CVXPY, TA, Transformers, PyTorch and tokenizers.

Do not move these into mandatory runtime dependencies without justification.

## Passlib/bcrypt security finding

Versions observed:

- passlib 1.7.4
- bcrypt 4.2.1

Findings:

- Passlib reads the removed `bcrypt.__about__` attribute, producing a trapped compatibility warning.
- Password hashing and verification worked for normal and Unicode passwords.
- A security issue was discovered: bcrypt silently truncates passwords beyond 72 bytes, while `RegisterRequest` allowed up to 128 characters.
- A proposed longer-term migration to Argon2id was recorded.
- No authentication implementation change was made during environment preparation.

This is a dedicated deferred security-hardening task. Do not silently ignore it.

## Frontend

- `npm install` completed successfully.
- 439 packages installed.
- `package-lock.json` generated and preserved.
- Next.js generated `next-env.d.ts` preserved.
- `*.tsbuildinfo` added to `.gitignore`.
- Existing two TypeScript errors remain deferred to frontend integration.
- ESLint initialization remains deferred.

No frontend architecture rewrite was performed.

---

# 8. POSTGRESQL ENVIRONMENT — COMPLETED AND VERIFIED

PostgreSQL 18.6 is installed locally on Windows.

Windows service:

`postgresql-x64-18`

Host:

`localhost`

Port:

`5432`

## Existing database resources

The user already had:

- `munchly` database, owned by `munchly`.
- `postgres` database, owned by `postgres`.
- Original `stockpile` database, owned by `postgres`.

These databases were preserved and not deleted or renamed.

## New application role

Created:

`stockpile`

Role properties:

- LOGIN enabled.
- Superuser disabled.
- CREATEDB disabled.
- CREATEROLE disabled.
- BYPASSRLS disabled.

## New databases

| Database | Owner |
|---|---|
| `stockpile_db` | `stockpile` |
| `stockpile_test_db` | `stockpile` |

## Extensions

Both databases contain:

- `pgcrypto` 1.4
- `uuid-ossp` 1.1

Functions `uuid_generate_v4()` and `digest()` were verified.

## Environment configuration

Local `.env` was created from `.env.example`.

It contains application database credentials and is ignored by Git.

Never print, expose, or request the actual password.

## Seven connectivity checks passed

1. Synchronous connection to `stockpile_db` using psycopg2.
2. Asynchronous connection to `stockpile_db` using asyncpg.
3. Synchronous and asynchronous connections to `stockpile_test_db`.
4. Application role permissions and database ownership.
5. Required extensions in both databases.
6. `.env` ignored by Git.
7. Application Settings load correctly with PAPER mode.

Application settings confirmed:

- app_name: StockPile
- app_env: development
- trading_mode: PAPER
- initial_capital: ₹5,000 INR
- leverage_enabled: false
- short_selling: false

Both databases initially had zero public tables before Stage 0.2 migrations.

---

# 9. PHASE 0 — STAGE 0.2: DATABASE & INGESTION INTEGRITY COMPLETED

Stage 0.2 has been implemented, tested and verified.

Do not repeat this stage.

## 9.1 ORM changes

### `analysis.py`

Added missing `Decision` enum values:

- `STRONG_BUY`
- `INSUFFICIENT_EVIDENCE`

These now match CompositeScorer outputs.

### `instrument.py`

Updated `ExchangeListing` index:

- `ix_exchange_symbol` on `(exchange, symbol)` now has `unique=True`.
- Preserved `uq_instrument_exchange` on `(instrument_id, exchange)`.

### `market_data.py`

Added to `MarketIndex`:

- `source` — `String(32)`
- `retrieved_at` — `DateTime(timezone=True)`

### `trading.py`

Added to `Trade`:

- `sebi_fee` — `Numeric(12, 4)`, default 0.

## 9.2 Alembic configuration

Updated `backend/alembic.ini`:

- `script_location = %(here)s/migrations`
- `prepend_sys_path = %(here)s/..`

Updated migration environment `env.py`:

- Supports `ALEMBIC_DATABASE_URL`.
- Avoids passing credential-bearing URLs through configparser.
- Passes URLs directly to SQLAlchemy engine creation.
- Uses `pool.NullPool`.
- Enables `compare_type=True`.

## 9.3 Initial migration

Created:

`52711de87331_initial_schema.py`

Migration contains:

- 24 domain tables.
- 7 PostgreSQL enum types.
- Alembic version table.

Enums:

- `decision_enum`
- `exchange_enum`
- `market_cap_category_enum`
- `order_status_enum`
- `proposal_status_enum`
- `side_enum`
- `trading_mode_enum`

Explicit enum cleanup was implemented in downgrade using `drop(bind, checkfirst=True)`.

## 9.4 Migration verification

On `stockpile_test_db`:

1. Upgrade to head.
2. Downgrade to base.
3. Upgrade to head again.
4. Run `alembic check`.

All succeeded.

On `stockpile_db`:

- Applied the reviewed initial migration.
- Verified 24 domain tables.
- Verified 7 enums.
- Confirmed migration revision `52711de87331 (head)`.

Both databases report:

`No new upgrade operations detected.`

## 9.5 OHLCV validator

Updated `validators.py`.

The validator now rejects:

- Non-positive prices.
- Out-of-bounds prices.
- Invalid OHLC relationships.
- `high < low`.
- Non-numeric or null fields.
- Invalid dates.
- Duplicate dates.

Supports:

`validate(df, *, require_volume=True)`

Also:

- Returns native Python integer counts.
- Uses `fill_method=None` for `pct_change()`.
- Supports index OHLCV records with `require_volume=False`.

## 9.6 Instrument loader

Updated `instrument_loader.py`.

Implemented:

- ISIN normalization.
- 12-character ISIN validation.
- ISO 6166-style structure validation.
- Explicit rejection of missing or malformed ISINs.
- No fabricated `INE-*` or `NSE-*` identifiers.
- Correct `MarketCapCategory.LARGE/MID/SMALL/MICRO` values.
- `None` for missing or non-positive market capitalization.
- Preserved NSE series such as EQ, BE and SM in `ExchangeListing.segment`.
- `parse_nse_equity_csv()`.
- Session-injected `ingest_instruments()`.
- Idempotent ingestion behavior.

## 9.7 Price loader

Updated `price_loader.py`.

Implemented:

- Correct `MarketPrice.trading_date` field mapping.
- Required non-empty source provenance.
- Timezone-aware UTC `retrieved_at`.
- OHLCV validation before persistence.
- Preservation of `adjusted_close=None` when unavailable.
- Session-injected `ingest_ohlcv()`.
- Correct daily-return calculations.
- Safe Decimal-to-float conversion.

DailyReturn fields correctly populated:

- `date`
- `return_1d`
- `return_5d`
- `return_20d`
- `return_60d`

Idempotent update behavior implemented.

## 9.8 Index loader

Updated `index_loader.py`.

Implemented:

- Correct `MarketIndex.name` mapping.
- Correct `MarketIndex.date` mapping.
- Preserved `volume=None` instead of fabricating zero.
- Required source provenance.
- UTC retrieval timestamps.
- `ingest_index_ohlcv()`.
- OHLCV validation using `require_volume=False`.

## 9.9 Tests added

Created:

`tests/test_ingestion_and_db.py`

Added 12 deterministic unit/integration tests covering:

1. ISIN validation.
2. Market-cap classification.
3. NSE CSV parsing.
4. OHLCV validator edge cases.
5. Reflected database schema parity.
6. Multi-series instrument ingestion.
7. Symbol-conflict rejection.
8. OHLCV provenance and adjusted-close preservation.
9. DailyReturn lookback calculations.
10. Nullable index volume.
11. Idempotent ingestion reruns.
12. Transaction rollback atomicity.

Synthetic fixtures are deterministic and are not represented as actual market observations.

## 9.10 Final verification

After final code edits:

| Verification | Result |
|---|---|
| Ruff on 11 touched Python files | Passed |
| Complete pytest suite | 85 passed |
| Test failures | 0 |
| Skipped tests | 0 |
| Python compileall | Passed |
| FastAPI imports | Passed |
| API schemas imports | Passed |
| API routes | 34 |
| Both DB migration states | Head |
| Both DB Alembic checks | Clean |
| Domain tables per DB | 24 |
| Enums per DB | 7 |
| Leaked test rows | 0 |

Final test result:

`85 passed in 1.48s`

Both databases had zero leaked test rows after integration tests.

## 9.11 Documentation updated

- `docs/PHASE0_STAGE_0_2_REPORT.md`
- `docs/PROJECT_STATE.md`
- `docs/TODO.md`
- `docs/DECISIONS.md`

Added:

`ADR-010`

Stage 0.2 is complete.

---

# 10. CURRENT KNOWN DEFERRED ISSUES

The following issues were discovered during the initial baseline audit and must be checked against current code before Stage 0.3.

Stage 0.2 did not claim to resolve them.

## Fundamental analysis

1. `FundamentalAnalyzer` potential `years` UnboundLocalError on EPS-only records.
2. Piotroski F-score unconditional default point and questionable proxy substitutions.
3. Need to ensure insufficient data does not produce an artificially positive score.
4. Need transparent treatment of missing historical financial values.
5. Sector benchmarks need reliable sector-specific comparisons.

## Technical analysis

1. Supertrend initial direction was inverted.
2. TechnicalScorer and TechnicalAnalyzer score keys were incompatible.
3. Cross-sectional momentum expected cumulative price-index inputs rather than return-series inputs.
4. Indicator warm-up periods and missing values require explicit treatment.

## Risk engine

1. Portfolio weights and return columns may be misaligned during sorting.
2. Cash calculation may incorrectly depend on the first holding.
3. Empty holdings may produce incorrect cash/portfolio values.
4. Zero average daily volume may bypass liquidity checks.
5. Portfolio risk calculations need known-answer tests.
6. VaR/CVaR, beta, volatility, drawdown, Sharpe and Sortino require numerical verification.

## ML

1. RandomForest calibration previously used the test set.
2. Evaluation reused test data used for calibration.
3. 252-day momentum feature could eliminate small datasets.
4. Need strict chronological splits.
5. Need purged walk-forward validation.
6. Need prevention of look-ahead and target leakage.
7. No production-quality trained models are established.

## Other deferred tasks

- PaperBroker persistence and transaction integrity.
- Risk revalidation at trade approval.
- Indian transaction cost reconciliation.
- Authentication security hardening.
- Argon2id password hashing evaluation.
- API/frontend integration.
- JWT authentication in frontend.
- Scanner/risk/portfolio endpoints.
- Docker import path and build issues.
- ESLint setup.
- Frontend TypeScript errors.
- Backtesting implementation.
- Scheduler implementation.
- AI/RAG research assistant.
- Market-data provider integration.
- Production observability and deployment.

Do not expand Stage 0.3 to solve all these unrelated tasks.

---

# 11. NEXT MILESTONE — STAGE 0.3: ENGINE & ML FINANCIAL CORRECTNESS

The previous conversation authorized Stage 0.2 only. Stage 0.3 has NOT started.

The user is now preparing to authorize Stage 0.3 after reviewing the handoff.

The purpose of Stage 0.3 is to make the existing fundamental, technical, quantitative and ML calculations mathematically correct, financially defensible and independently testable.

## Suggested workstream A — Fundamental engine

Review and correct:

- FundamentalAnalyzer edge cases.
- Piotroski F-score calculation.
- Missing-data behavior.
- Historical financial comparison.
- Ratio calculations.
- Sector-aware scoring.
- Financial metric provenance.
- Explicit insufficient-evidence states.

Requirements:

- No unconditional score bonuses.
- No silent financial substitutions.
- Do not assign positive points when the required evidence is missing.
- Distinguish zero from unavailable.
- Test each Piotroski component independently.
- Add known-answer fixtures.
- Document any proxy methodology and limitations.

## Suggested workstream B — Technical engine

Review and correct:

- Supertrend direction initialization.
- ATR and indicator warm-up.
- TechnicalAnalyzer output schema.
- TechnicalScorer compatibility.
- Momentum and relative-strength input semantics.
- NaN and insufficient-history behavior.

Requirements:

- Verify indicators using small deterministic known-answer datasets.
- Test rising, falling, flat and volatile price series.
- Ensure score outputs have consistent keys and documented ranges.
- Do not use future observations.

## Suggested workstream C — Quantitative factors

Review:

- Value factor.
- Momentum factor.
- Quality factor.
- Low-volatility factor.
- Size factor.
- Cross-sectional ranking.
- Normalization.
- Missing-factor treatment.
- Sector neutrality where appropriate.

Baseline factor weights:

| Factor | Weight |
|---|---:|
| Value | 25% |
| Momentum | 25% |
| Quality | 25% |
| Low volatility | 15% |
| Size | 10% |

Check whether missing factors are incorrectly replaced with a neutral 0.5 and whether factor scores remain statistically and economically meaningful.

Do not arbitrarily change weights. Any methodology change must be justified and documented.

## Suggested workstream D — ML correctness

Review and fix:

- Training/test separation.
- Calibration leakage.
- Chronological splitting.
- Small-sample feature engineering.
- 252-day momentum handling.
- Target alignment.
- Purged walk-forward validation.
- Model evaluation.
- Reproducibility.

Requirements:

- Never calibrate on the final test set.
- Never fit transformations using future or held-out observations.
- Ensure target windows do not overlap improperly with validation windows.
- Do not fabricate model-performance claims.
- Do not deploy a model simply because it trains successfully.
- Report sample size and class imbalance.
- Test small datasets.
- Use deterministic random seeds.

## Suggested workstream E — Composite scoring and decision quality

Review:

- Fundamental score.
- Technical score.
- Momentum score.
- News/sentiment score.
- Quantitative score.
- Missing-component renormalization.
- Hard vetoes.
- Soft governance caps.
- Decision labels.

Baseline weights:

| Component | Weight |
|---|---:|
| Fundamental | 30% |
| Technical | 25% |
| Momentum | 20% |
| News/sentiment | 10% |
| Quantitative | 15% |

Baseline thresholds:

| Score | Decision |
|---|---|
| 80+ | STRONG_BUY |
| 65+ | BUY |
| 45+ | HOLD |
| 25+ | WATCH |
| Below 25 | AVOID |

Existing hard vetoes include suspended instruments, stale data, liquidity and insufficient coverage.

Review whether these weights and thresholds behave correctly. Do not change them without evidence and explicit methodology documentation.

The `INSUFFICIENT_EVIDENCE` decision enum was already added in Stage 0.2.

## Stage 0.3 testing requirements

Add focused tests for:

- Fundamental known-answer cases.
- Empty and incomplete financial statements.
- Piotroski individual components.
- Technical indicator known-answer cases.
- Supertrend rising/falling/flat series.
- TechnicalScorer schema compatibility.
- Momentum input semantics.
- Factor ranking and missing values.
- Composite score boundaries.
- Hard veto behavior.
- ML leakage prevention.
- Chronological split integrity.
- Small training datasets.
- Deterministic results.

Run the complete test suite after implementation.

## Stage 0.3 boundaries

Do not:

- Start frontend redesign.
- Implement production data providers.
- Enable live trading.
- Start AI/RAG implementation.
- Rewrite the backend architecture.
- Rework database migrations without a demonstrated need.
- Build a complete backtesting engine unless explicitly included in a later stage.
- Change risk policy defaults without approval.
- Modify unrelated files.

Stage 0.3 must be independently reviewed before Stage 0.4 begins.

---

# 12. REQUIRED AGENT WORKFLOW FOR FUTURE STAGES

Use the configured subagents strategically.

For Stage 0.3:

### Quant researcher

Ask `quant-researcher` to independently inspect:

- Fundamental score formulas.
- Piotroski implementation.
- Technical scoring semantics.
- Factor construction.
- Composite scoring methodology.
- Known-answer test expectations.

Its role is financial methodology review, not unrestricted code modification.

### ML engineer

Ask `ml-engineer` to inspect:

- FeatureBuilder.
- TargetBuilder.
- DatasetBuilder.
- Trainer.
- Calibration.
- Chronological splitting.
- Leakage risks.
- Small-sample handling.

Require explicit evidence that the test set is never used during fitting or calibration.

### Backend architect

Use `backend-architect` for:

- Engine integration contracts.
- Shared output schemas.
- Dependency boundaries.
- API compatibility where directly affected.

Do not request broad architectural rewrites.

### QA/security engineer

Use `qa-security-engineer` for independent read-only inspection and test execution.

It should:

- Review implementation diffs.
- Run focused tests.
- Identify regressions.
- Check financial edge cases.
- Verify no credentials or secrets were introduced.
- Confirm PAPER-only safety.

It must not independently modify implementation files.

### Primary Gemini agent

Gemini remains responsible for:

- Coordinating work.
- Reading existing files.
- Making bounded implementation changes.
- Integrating specialist feedback.
- Running tests.
- Updating documentation.
- Reporting exact changes.

Do not create parallel agents for trivial tasks.

---

# 13. REQUIRED ENGINEERING WORKFLOW

For every future stage:

1. Inspect the exact files involved.
2. Identify existing tests.
3. Establish a minimal reproduction for each bug.
4. Obtain specialist review when appropriate.
5. Implement the smallest correct change.
6. Add regression tests.
7. Run focused tests.
8. Run the full suite at milestone completion.
9. Run Ruff and Python compilation.
10. Review Git diff and unintended changes.
11. Update `PROJECT_STATE.md`, `TODO.md`, and methodology/decision documentation where applicable.
12. Produce a completion report.
13. Stop and await authorization for the next stage.

For database changes:

- Review migration DDL.
- Test migrations on `stockpile_test_db`.
- Never casually drop production or user databases.
- Do not run destructive operations without explicit approval.
- Preserve the separate original `stockpile` and `munchly` databases.

For financial calculations:

- Use deterministic known-answer tests.
- Document formulas.
- Explicitly represent unavailable data.
- Preserve source and timestamp provenance.
- Test numerical boundaries and extreme values.

---

# 14. GIT AND CHANGE MANAGEMENT

The original baseline branch was `main` at `403dd87`, but subsequent changes have occurred.

The current branch, HEAD and working-tree status MUST be inspected at the beginning of the new conversation.

Do not assume changes are committed.

Do not discard uncommitted work.

Do not reset, clean, rebase or rewrite history without explicit approval.

Expected historical additions include:

- Antigravity configuration and instructions.
- Dependency restructuring.
- Frontend package lock and generated files.
- StockPile documentation.
- Initial Alembic migration.
- Updated ORM models.
- Corrected ingestion loaders.
- New ingestion/database tests.

Verify actual Git status rather than assuming every item is still uncommitted.

---

# 15. IMMEDIATE TASK FOR THIS NEW CONVERSATION

Do NOT start coding immediately.

Perform a concise continuation review:

1. Confirm all project instructions and rules.
2. Read the Stage 0.1 and Stage 0.2 reports.
3. Inspect Git status and current branch.
4. Verify the Stage 0.2 migration is present.
5. Verify current Alembic head on both StockPile databases.
6. Inspect the current implementations of the fundamental, technical, quantitative, composite-scoring and ML modules.
7. Compare actual code against the deferred issues in this handoff.
8. Identify which baseline bugs remain, which are already fixed, and which have changed.
9. Propose a bounded Stage 0.3 task sequence with dependencies and exit criteria.

Do not repeat tests that have already passed unless they are needed to verify the current state or detect regressions.

Do not edit files during this review.

Then wait for the user's approval.

---

# 16. FINAL CONTEXT

StockPile has already completed substantial foundational work.

Completed:
- Product direction and engineering rules.
- Antigravity configuration.
- Baseline audit.
- Python environment and dependency restructuring.
- Frontend dependency installation.
- PostgreSQL provisioning.
- Database connectivity verification.
- ORM corrections.
- Initial Alembic migration.
- Instrument, price and index loader corrections.
- OHLCV validation.
- Daily return calculation.
- Deterministic database integration tests.
- Transaction rollback and idempotency tests.
- Documentation updates.

Latest reported test result:

**85 passed, 0 failed, 0 skipped.**

Both StockPile databases are migrated to:

`52711de87331 (head)`

The next authorized milestone is intended to be:

**Stage 0.3 — Engine & ML Financial Correctness.**

The product remains PAPER-only with ₹5,000 initial paper capital. No production market-data provider has been selected.

The goal is to build a financially reliable, explainable Indian investment intelligence platform. Prioritize correctness, evidence, maintainability, and token efficiency over adding features quickly.

Continue from the actual repository state. Do not start over.