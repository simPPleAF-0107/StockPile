# StockPile — System Architecture

## 1. High-Level Design

StockPile is an Indian equity investment intelligence and research platform (with optional paper-trading validation) that separates market ingestion, deterministic financial analysis, ML inference, independent risk enforcement, human trade approval, and UI presentation into distinct layers:

```text
NSE / BSE / Yahoo Finance
        │
        ▼
[Data Layer: providers/ + ingestion/ + validation/]
        │
        ▼
[PostgreSQL (SQLAlchemy 2.0 ORM, 19 tables) + Redis (Docker Compose)]
        │
        ├──► [1. Fundamental Engine]   (Piotroski, Altman Z, Sector Benchmarks)
        ├──► [2. Technical Engine]     (13 Indicators, Signals, Score)
        ├──► [3. ML Pipeline (ml/)]    (Point-in-Time Features, RF/XGBoost)
        ├──► [4. Sentiment Engine]     (Keyword Classification, Impact Scoring)
        └──► [5. Quant Factor Engine]  (Value/Mom/Quality/LowVol/Size + Regime)
                    │
                    ▼
          [CompositeScorer]  ──(Score 0-100 + Hard Vetoes)──► Decision
                    │
                    ▼
          [Independent RiskEngine] (8 Hard Gates + VaR/CVaR + PositionSizer)
                    │
                    ▼
     [Human Approval Flow (/proposals)] ──(PAPER mode)──► PaperBroker
                    │
                    ▼
      [FastAPI (/api/v1) ◄── Next.js 15 Dark Terminal UI (localhost:3000)]
```

## 2. Directory Responsibilities

- **`backend/app/core/`**: Configuration guards (`config.py`), HS256 JWT + `bcrypt` auth (`security.py`, `dependencies.py`), and IST market session calendar (`market_calendar.py`).
- **`backend/app/database/`**: Async (`asyncpg`) + sync (`psycopg2`) engines (`session.py`) and 12 SQLAlchemy 2.0 model modules (`models/`).
- **`backend/app/data/`**: Provider interfaces & adapters (`providers/`), bulk/incremental loaders (`ingestion/`), and `OHLCVValidator`/`FundamentalValidator`/`TradeValidator` (`validation/`).
- **`backend/app/engines/`**: Independent domain engines (`technical/`, `fundamental/`, `scoring/`, `risk/`, `sentiment/`, `quant/`, plus stub `prediction/`).
- **`backend/app/portfolio/`**: `IndianTradingCosts`, `PositionSizer`, `PaperBroker`, and `BacktestMetrics` (`manager.py`).
- **`backend/app/api/`**: Pydantic v2 schemas (`schemas.py`), FastAPI routers (`auth`, `market`, `analysis`, `portfolio`, `proposals`, `endpoints`), and app wiring (`main.py`).
- **`ml/`**: Point-in-time `FeatureBuilder`, `TargetBuilder`, `DatasetBuilder`, and `ModelTrainer`/`ModelRegistry`.
- **`frontend/`**: Next.js 15 App Router pages, `Sidebar`, `ApiClient` (`services/api.ts`), and `/api/*` rewrite proxy in `next.config.js`.
- **`.agents/`**: Workspace rules, 11 progressive skills (domain engines + integration debugging, data validation, Indian compliance), 4 specialist subagents, lifecycle hooks, and disabled MCP configuration template.

## 3. Canonical Engine Contract (Phase 0 Target — ADR-008)

To eliminate API/UI/DB drift across analytical modules, all engines (`technical`, `fundamental`, `sentiment`, `quant`, `scoring`) are targeted to converge on one canonical Pydantic output contract (`AnalysisResult`: `symbol`, `component`, `score`, `signals`, `evidence`, `warnings`, `data_timestamp`, `data_coverage`, `methodology_version`).

## 4. Security & Execution Boundaries

1. **Auth Boundary:** Non-public endpoints depend on `get_current_user` and filter `Portfolio`, `TradeProposal`, and `Watchlist` queries by `user_id`.
2. **Risk Independence:** `RiskEngine` enforces position, stock, sector, cash reserve, staleness, liquidity, and drawdown gates independently of composite/ML scores.
3. **Human-in-the-Loop Execution:** `TRADING_MODE=PAPER` is enforced in config; an LLM assistant cannot place orders, size trades without deterministic checks, or approve proposals.
