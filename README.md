# StockPile — Indian Equity Investment Intelligence & Research Platform

**Point-in-Time Quantitative Research, Corporate-Action-Aware Backtesting & Human-Approved Paper Trading (`INR 5,000` Initial Capital | `PAPER` Mode Enforced)**

> **PAPER TRADING & RESEARCH PLATFORM ONLY**
> Live execution is disabled (`TRADING_MODE=PAPER` enforced at configuration, database, and service boundaries). StockPile does **not** constitute investment advice or guarantee returns. Canonical databases (`stockpile_db`, `stockpile_test_db`) currently contain `0` historical domain rows; all completed Stage 1.3–1.4 quantitative runs are strictly gated at **`L1_TECHNICAL`** on deterministic synthetic fixtures until licensed NSE/BSE data is procured and ingested.

---

## Overview

StockPile (evolved from early `ArthNex AI` scaffolding) is an institutional-minded Indian equity (`NSE` / `BSE`) investment intelligence, causal backtesting, and quantitative factor research platform designed around deterministic financial math and point-in-time (`PIT`) integrity:

- **Point-in-Time Market & Fundamental Data Pipeline:** Survivorship-aware historical universe tracking (`[listed_date, delisted_date]` & half-open `[effective_from, effective_to)` index constituent intervals), SHA-256 idempotent ingestion batches, normalized `INR`-only validation, corporate-action adjustment (`SPLIT`, `BONUS`, `DIVIDEND`, fail-closed `RIGHTS`/`MERGER` slicing), and SEBI LODR PIT fundamental revisions (`< 15:30 IST` holiday/weekend cutoff).
- **Deterministic Analytical Engines:** Standalone Fundamental (`Piotroski F-Score`, `Altman Z`, profitability/growth), Technical (`RSI`, `MACD`, `Bollinger`, `ADX`, `Supertrend`, `Ichimoku`), Quantitative Factor, Sentiment, ML (`train/val/test` chronological splits), Composite Scorer, and Independent Risk Engine (`8` hard gates).
- **Chronological Backtesting Engine & API (`Stage 1.3`):** Signal-close-$t$ to next-session-open-$t+1$ execution, `T+1` settlement, FIFO lots, pre-split dividend receivables, configurable Indian statutory delivery cost presets (`india_delivery_configurable_v1`, `stage05_paper_v1`), full PostgreSQL persistence (`33c8a72e4933`), IDOR user isolation, and idempotency keys.
- **Multi-Stock Quantitative Research Engine (`Stage 1.4 WS1–WS3`, `L1_TECHNICAL`):** Static `FACTOR_REGISTRY` (`21` canonical `22`-field `FactorSpec` specifications, `5` Tier-A primaries, zero runtime `eval()`), single-track SEBI LODR TTM aggregator (`Q4` synthesis + restatement drift safeguard, `Q2` rolling OCF/FCF, `BookEquity = total_equity` else `TA - TL`), causal dual-date forward returns & delisting `-100%` stress ledger, 7-code missingness precedence, `20`-field `PITPanel`, pure-NumPy PSD `1/T` Bartlett HAC (`stats.py`), 4-scenario Monte Carlo Type-I calibration, non-overlapping IC/ICIR, Jegadeesh–Titman `K`-tranches, Holm-Bonferroni / BY + `TrialCounterLedger`, periodic DSR, causal regime-dummy HAC OLS (`regimes.py`), Track A/B purged/embargoed `HoldoutLockRegistry` (`splits.py`), `FactorQuintileStrategy` + `L3a`/`EqualWeight`/`L3b` adapter (`backtest_adapter.py`), and run-level `_CausalBacktestAdjustmentCache` (`5.77x` per-call adjustment speedup).
- **Human-Approved Paper Trading Terminal:** Next.js 15 dark terminal UI behind a same-origin BFF `/api/[...path]` proxy with Argon2id + JWT authentication and mandatory explicit human approval & expiry revalidation on every paper order.

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         StockPile Architecture                          │
│                                                                         │
│  PIT Ingestion & Providers ──▶ CA Clean-Slice & SEBI LODR Fundamentals  │
│         (INR-only, SHA-256)          │                  │               │
│                                      ▼                  ▼               │
│  [Analysis Engines: Fund · Tech · Quant · ML · Sentiment]  [Research]   │
│                     │                                    (PITPanel, HAC │
│                     ▼                                     & L3 Adapter) │
│          Composite Scorer + Independent Risk Gates                      │
│                     │                                                   │
│        ┌────────────┴─────────────────────────┐                         │
│        ▼                                      ▼                         │
│  Trade Proposals ──▶ Human Approval     Chronological BacktestEngine    │
│        │            (Expires & Gates)   (Next-Open, T+1, INR Costs)     │
│        ▼                                      │                         │
│  Paper Broker (INR 5,000, PAPER Only)   PostgreSQL Persistence & API    │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## Current Platform Status (`2026-12-03`)

| Phase / Stage | Status | Highlights & Verification |
| :--- | :---: | :--- |
| **Phase 0 (`Stages 0.1–0.7`)** | **Complete** | Alembic PostgreSQL baseline, engine/ML/risk fixes, canonical `AnalysisResult`, `PAPER` DB/service constraints, JWT/Argon2id auth, Next.js 15 BFF proxy & UI, E2E acceptance (`GO / APPROVED`). |
| **Phase 1 (`Stages 1.1–1.2.1`)** | **Complete** | Historical universe/constituent schema (`4adebb6a26ed`), corporate-action normalization (`58e28da1e0db`), CSV/market-cap loaders, offline `LocalCSV` & `Synthetic` providers, `/api/v1/data/*` endpoints. |
| **Phase 1 (`Stage 1.3 WS3–WS6`)** | **Complete** | `BacktestEngine`, statutory fee schedules, persistence migration `33c8a72e4933` (`30` tables / `29` domain tables across `stockpile_db` & `stockpile_test_db`), `/api/v1/backtests/*`, live Uvicorn E2E (`GO / APPROVED`). |
| **Phase 1 (`Stage 1.4 WS1–WS3`)** | **Complete & Accepted (`L1_TECHNICAL`)** | Research blueprint (`WS1`), PIT panel & `21`-spec factor engine (`WS2`), PSD `1/T` Bartlett HAC, Monte Carlo Type-I calibration, JT `K`-tranches, BY/Holm/DSR, regime HAC, purged splits, `FactorQuintileStrategy` + L3 adapter & `_CausalBacktestAdjustmentCache` (`WS3`), `248/248` tests passing, dual Quant + QA `GO`. |
| **Recommendation 2A (`Vendor & Strategy`)** | **Complete (Planning Only)** | Indian exchange/vendor research, `NSE Non-Display` (`w.e.f. 2026-04-01`) & `BSE` (`Feb 2025`) tariff audit, vendor shortlist, and **Strategy C (Hybrid)** decision memo (`2B` gated on written rulings/quotes). |
| **Phase 1 (`Stage 1.4 WS4` & `1.5–1.8`)** | **NOT Authorized** | Research registry ORM/API (`WS4`), causal regime history (`1.5`), ML upgrades (`1.6`), optimizer (`1.7`), AI assistant (`1.8`), UI exposure & P0 hardening await explicit per-milestone owner approval. |

See [PROJECT_STATE.md](./docs/PROJECT_STATE.md), [PHASE1_ROADMAP.md](./docs/PHASE1_ROADMAP.md), [PHASE1_STAGE_1_4_WORKSTREAM_3_REPORT.md](./docs/PHASE1_STAGE_1_4_WORKSTREAM_3_REPORT.md), and [PHASE1_RECOMMENDATION_2A_DEPLOYMENT_STRATEGY_MEMO.md](./docs/PHASE1_RECOMMENDATION_2A_DEPLOYMENT_STRATEGY_MEMO.md) for full verified details.

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Backend API** | Python 3.11+, FastAPI (`0.115.6`), Uvicorn (`0.34.0`), Pydantic v2 (`2.10.4`), `structlog` |
| **Database & Migrations** | PostgreSQL, SQLAlchemy 2.0 (`asyncpg` + `psycopg2`), Alembic (`1.14.1`) — **`30` tables (`29` domain + `alembic_version`)** at revision `33c8a72e4933` |
| **Security & Auth** | `argon2-cffi` (with legacy `bcrypt` login migration), `python-jose` `HS256` JWT + `HttpOnly` refresh cookies (`jti`) |
| **Quantitative & Research** | NumPy (`1.26.4`), Pandas (`2.2.3`), SciPy (`1.14.1`), PyArrow (`18.1.0`) |
| **ML Pipeline (Optional)** | Scikit-learn, XGBoost, LightGBM, SHAP (`backend/requirements-ml.txt`) |
| **Frontend Terminal** | Next.js 15 (`15.1.0`), React 19, TypeScript (`5.7.2`), Tailwind CSS, Radix UI, Lightweight Charts (`4.2.2`), Recharts |

---

## Quick Start

### Prerequisites

- Python **3.11+**
- Node.js **20+**
- PostgreSQL **15+** (tested on PostgreSQL 18.6)
- Git

### 1. Clone & Configure

```bash
git clone https://github.com/simPPleAF-0107/StockPile.git
cd StockPile
cp .env.example .env
# Update .env with local PostgreSQL credentials and a unique 64-char SECRET_KEY
```

### 2. Initialize PostgreSQL

```bash
# Create canonical database / role (or configure Docker Postgres)
psql -U postgres -f scripts/init_db.sql
# Apply Alembic migrations from repository root
alembic -c backend/alembic.ini upgrade head
```

### 3. Backend Setup & Run (`Repository Root`)

Run Python tools and FastAPI from the **repository root** so `backend.*` imports resolve cleanly:

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r backend/requirements.txt
# Optional dev / ML packages:
pip install -r backend/requirements-dev.txt

# Verify schema parity
alembic -c backend/alembic.ini check

# Start FastAPI backend
uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```

### 4. Frontend Setup & Run

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000) (the Next.js BFF route `/api/[...path]` proxies requests to FastAPI on port `8000`).

---

## Repository Structure

```text
StockPile/
├── .agents/                          # Workspace rules, specialist agents, domain skills & hooks
├── backend/
│   ├── app/
│   │   ├── api/                      # FastAPI routers: auth, data, market, analysis, portfolio,
│   │   │                             #   proposals, backtests, endpoints (scanner/risk/watchlist/assistant)
│   │   ├── backtesting/              # Stage 1.3–1.4 engine: types, costs, execution, strategies
│   │   │                             #   (incl. FactorQuintileStrategy), metrics, engine, data_loader (_load_dataset_core)
│   │   ├── core/                     # Argon2id/JWT security, dependencies, Indian market calendar
│   │   ├── data/
│   │   │   ├── ingestion/            # Universe, price, index, instrument, fundamental, CSV, market-cap, batches
│   │   │   ├── normalization/        # Corporate actions (split/bonus/div/rights quarantine) & adjuster
│   │   │   ├── providers/            # Provider base, LocalCSV, Synthetic, external adapters (fallback gated)
│   │   │   └── validation/           # OHLCV, fundamental & trade validators
│   │   ├── database/
│   │   │   ├── models/               # SQLAlchemy 2.0 ORM models (29 domain tables)
│   │   │   ├── repositories/         # Data access repositories
│   │   │   └── session.py            # Async & sync PostgreSQL session factories
│   │   ├── engines/                  # Contracts & standalone analytical engines:
│   │   │                             #   fundamental, technical, scoring, sentiment, risk, prediction, quant
│   │   ├── portfolio/                # Portfolio manager & paper-trading Decimal broker accounting
│   │   ├── research/                 # Stage 1.4 PIT research & inference engine:
│   │   │                             #   specs, corporate_actions, fundamentals, forward_returns, factors,
│   │   │                             #   processor, panel, stats, regimes, splits, backtest_adapter
│   │   ├── services/                 # AnalysisService, PaperTradingService, BacktestService
│   │   ├── config.py                 # Pydantic settings (TRADING_MODE=PAPER & fallback guardrails)
│   │   └── main.py                   # FastAPI application entrypoint
│   ├── migrations/                   # Alembic environment & 5 versioned migrations -> 33c8a72e4933 (head)
│   ├── requirements.txt              # Core backend dependencies
│   ├── requirements-dev.txt          # pytest, ruff, mypy tooling
│   ├── requirements-ml.txt           # Optional scikit-learn, xgboost, lightgbm, shap
│   ├── alembic.ini
│   └── Dockerfile
├── docs/                             # Source-of-truth engineering state, ADRs, roadmap, Stage & 2A reports
├── frontend/                         # Next.js 15 App Router dark financial-terminal UI & BFF proxy
├── ml/                               # Point-in-time feature builder & XGBoost/RF training pipeline
├── scripts/                          # PostgreSQL init scripts
├── tests/                            # Pytest suite (248 tests incl. WS2/WS3 & tests/fixtures/stage14_synthetic_fixture.py)
├── docker-compose.yml
├── pyproject.toml                    # Pytest, Ruff & Mypy configuration
└── README.md
```

---

## Analysis, Risk & Cost Model Details

### Composite Analysis Formula ([scoring/engine.py](./backend/app/engines/scoring/engine.py))

$$S = w_F F + w_T T + w_M M + w_N N + w_Q Q$$

Default weights: **Fundamental (30%)**, **Technical (25%)**, **ML (20%)**, **Sentiment (10%)**, **Quality (15%)** (`HOLD` / `INSUFFICIENT_EVIDENCE` enforced when data coverage or vetoes fail).

### Risk Management Hard Gates ([config.py](./backend/app/config.py))

The Risk Engine evaluates independently and vetoes violating proposals:

| Gate | Default Limit |
| :--- | :--- |
| Trading Mode | `PAPER` only (`LIVE` validator raises `ValueError`) |
| Initial Capital | `INR 5,000.00` |
| Max Risk per Position | `0.5%` of capital |
| Max Single Stock Allocation | `20.0%` |
| Max Sector Exposure | `35.0%` |
| Max Portfolio Drawdown | `5.0%` |
| Minimum Cash Reserve | `10.0%` |
| Leverage & Short Selling | Disabled (`false`) |
| External Provider Fallback | Disabled (`analysis_allow_provider_fallback=false`) |

### Configurable Backtest Cost Schedule ([backtesting/costs.py](./backend/app/backtesting/costs.py))

Default Stage 1.3 research preset `india_delivery_configurable_v1` models Indian delivery charges in `Decimal` *(marked `is_verified_exchange_tariff=False` until verified against live exchange/DP circulars)*:

| Component | Default Research Assumption |
| :--- | :--- |
| Brokerage | Zero (`INR 0.00`) or configurable `flat` / `capped_pct` / `floor_pct` |
| STT (Buy / Sell Delivery) | `0.10%` buy and `0.10%` sell |
| Exchange Transaction Charges | `0.00307%` |
| SEBI Turnover Fee | `0.0001%` |
| Stamp Duty (Buy) | `0.015%` |
| GST | `18.0%` on brokerage + exchange + SEBI charges |

---

## API Overview (`/api/v1`)

With FastAPI running, interactive docs are available at `/docs`, `/redoc`, and `/health`:

- **Auth (`/api/v1/auth`):** `/register`, `/login`, refresh/logout endpoints
- **Data Provenance (`/api/v1/data`):** Ingestion batch metadata inspection (`/batches`) & corporate actions
- **Market (`/api/v1/market`):** Market summary and index series
- **Analysis (`/api/v1/analysis`):** Full multi-engine analysis persistence & inspection
- **Portfolio & Proposals (`/api/v1/portfolios`, `/api/v1/proposals`):** Paper holdings, cash reconciliation, and human approval workflow
- **Scanner, Risk, Watchlist & Assistant (`/api/v1/scanner`, `/api/v1/risk`, `/api/v1/watchlists`, `/api/v1/assistant`):** Screener, risk reporting, watchlists, and research assistant
- **Backtesting (`/api/v1/backtests`):** Idempotent chronological simulation execution, status, trades, and equity curves

---

## Verification & Development Commands

Run all commands from the repository root (`d:\Projects\StockPile`):

```bash
# Full backend pytest suite (248 tests covering Phase 0 through Stage 1.4 WS3)
python -m pytest tests/ -q

# Focused Stage 1.4 Workstream 2 & 3 synthetic causality, stats & L3 suites
python -m pytest tests/test_stage14_ws2_research.py tests/test_stage14_ws3_stats_and_l3.py -v

# Static type checking (106 source files in backend/app + ml)
mypy --explicit-package-bases backend/app ml

# Lint checks on active Phase 1 research/ingestion/backtesting paths
ruff check backend/app/research backend/app/backtesting backend/app/data/ingestion tests/test_stage14_ws2_research.py tests/test_stage14_ws3_stats_and_l3.py

# Bytecode check
python -m compileall -q backend ml tests

# Alembic ORM vs PostgreSQL parity check
alembic -c backend/alembic.ini check
```

*(Note: Full backend test runs execute DB integration suites against `TEST_DATABASE_URL` / `stockpile_test_db` and leave canonical tables empty at `0` rows. Pre-existing Phase 0 modules retain `64` non-blocking Ruff items outside Stages 1.3–1.4; frontend checks run via `cd frontend && npx tsc --noEmit && npm run lint && npm test`.)*

---

## Key Documentation

- [docs/PROJECT_STATE.md](./docs/PROJECT_STATE.md) — Current verified project state, DB parity, and deferred scope
- [docs/DECISIONS.md](./docs/DECISIONS.md) — Architectural Decision Records (`ADR-001` through `ADR-017`)
- [docs/PHASE1_ROADMAP.md](./docs/PHASE1_ROADMAP.md) — 8-stage Quantitative Research & Intelligence roadmap
- [docs/PHASE1_STAGE_1_3_REPORT.md](./docs/PHASE1_STAGE_1_3_REPORT.md) — Consolidated Stage 1.3 backtesting & persistence report
- [docs/PHASE1_STAGE_1_4_WORKSTREAM_1_REPORT.md](./docs/PHASE1_STAGE_1_4_WORKSTREAM_1_REPORT.md) — Stage 1.4 statistical validation & schema blueprint
- [docs/PHASE1_STAGE_1_4_WORKSTREAM_2_REPORT.md](./docs/PHASE1_STAGE_1_4_WORKSTREAM_2_REPORT.md) — Stage 1.4 Workstream 2 PIT panel & factor engine report
- [docs/PHASE1_STAGE_1_4_WORKSTREAM_3_REPORT.md](./docs/PHASE1_STAGE_1_4_WORKSTREAM_3_REPORT.md) — Stage 1.4 Workstream 3 statistical inference, regime HAC, splits & L3 report
- [docs/PHASE1_RECOMMENDATION_2A_VENDOR_RESEARCH.md](./docs/PHASE1_RECOMMENDATION_2A_VENDOR_RESEARCH.md) — Indian market-data vendor & licensing research
- [docs/PHASE1_RECOMMENDATION_2A_CORRECTION_ADDENDUM.md](./docs/PHASE1_RECOMMENDATION_2A_CORRECTION_ADDENDUM.md) — NSE Non-Display, CMIE, tariff freshness & vendor evidence audit
- [docs/PHASE1_RECOMMENDATION_2A_DEPLOYMENT_STRATEGY_MEMO.md](./docs/PHASE1_RECOMMENDATION_2A_DEPLOYMENT_STRATEGY_MEMO.md) — Strategy C Hybrid planning decision memo

---

## Disclaimer & License

> **Educational and quantitative research software only.** StockPile does not provide financial or investment advice, does not claim empirical Indian equity profitability on empty or synthetic datasets, and keeps live trading permanently disabled (`TRADING_MODE=PAPER`).

Licensed under the **MIT License**.
