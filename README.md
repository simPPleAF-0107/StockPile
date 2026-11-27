# ArthNex AI — Investment Intelligence Platform

**AI-Powered Automated Investment & Trading System for the Indian Stock Market (NSE + BSE)**

> ⚠️ **PAPER TRADING ONLY** — Live trading is disabled. This system does not guarantee returns.
> Every recommendation requires evidence-based justification. The user approves all trades.

---

## What Is This?

ArthNex AI is an institutional-grade investment intelligence platform that:

- **Collects** live market data from NSE and BSE via broker APIs and financial data providers
- **Analyses** stocks using 5 independent engines (Fundamental, Technical, ML, Sentiment, Risk)
- **Scores** each stock with a weighted composite formula
- **Recommends** Buy / Hold / Sell / Watch decisions with supporting evidence
- **Manages risk** independently — the risk engine can veto any trade regardless of score
- **Executes** approved trades in Paper Trading mode (Broker API integration planned)

```
 ┌──────────────────────────────────────────────────────────┐
 │                    ArthNex AI Engine                     │
 │                                                          │
 │  Market Data → [Fund] [Tech] [ML] [Sentiment] [Risk]     │
 │                    ↓      ↓     ↓       ↓        ↓       │
 │                 Composite Scoring Engine                 │
 │                         ↓                                │
 │              Decision (BUY/HOLD/SELL/WATCH)              │
 │                         ↓                                │
 │               User Approval Required                     │
 │                         ↓                                │
 │              Paper Broker Execution                      │
 └──────────────────────────────────────────────────────────┘
```

## Architecture

| Layer | Technology | Purpose |
|-------|-----------|---------|
| **Backend API** | FastAPI + Python 3.11 | REST API, analysis orchestration |
| **Database** | PostgreSQL + SQLAlchemy 2.0 | Market data, instruments, portfolios |
| **Analysis Engines** | NumPy, Pandas, scikit-learn, XGBoost | Technical/fundamental/ML analysis |
| **Frontend** | Next.js 15 + React 19 + Tailwind CSS | Financial terminal dashboard |
| **ML Pipeline** | scikit-learn, XGBoost, LightGBM | Predictive models |
| **Task Scheduler** | APScheduler | Automated daily scans |

## Quick Start

### Prerequisites

- Python 3.11+
- Node.js 20+
- PostgreSQL 15+ (or Docker)
- Git

### 1. Clone & Configure

```bash
git clone <repo-url> StockPile
cd StockPile
cp .env.example .env
# Edit .env with your database credentials
```

### 2. Start PostgreSQL

```bash
# Option A: Docker
docker-compose up -d postgres

# Option B: Local PostgreSQL
psql -U postgres -f scripts/init_db.sql
```

### 3. Backend Setup

```bash
cd backend
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/Mac:
# source .venv/bin/activate

pip install -r requirements.txt

# Run database migrations
cd ..
alembic -c backend/alembic.ini upgrade head

# Seed instruments
python -m backend.app.data.ingestion.instrument_loader

# Load price data
python -m backend.app.data.ingestion.price_loader

# Start the API server
uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```

### 4. Frontend Setup

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000)

### 5. Full Stack with Docker

```bash
docker-compose up --build
```

## Project Structure

```
StockPile/
├── backend/
│   ├── app/
│   │   ├── api/              # FastAPI route handlers
│   │   │   ├── auth.py       # Registration, login, JWT
│   │   │   ├── analysis.py   # Stock analysis endpoints
│   │   │   ├── market.py     # Market data & indices
│   │   │   ├── portfolio.py  # Portfolio CRUD
│   │   │   ├── proposals.py  # Trade approval workflow
│   │   │   ├── endpoints.py  # Scanner, risk, watchlist, backtest
│   │   │   └── schemas.py    # Pydantic v2 request/response models
│   │   ├── core/             # Security, auth, market calendar
│   │   ├── data/
│   │   │   ├── ingestion/    # Instrument, price, index loaders
│   │   │   ├── providers/    # Yahoo Finance, NSE data providers
│   │   │   └── validation/   # OHLCV, fundamental, trade validators
│   │   ├── database/
│   │   │   ├── models/       # SQLAlchemy ORM models (14 tables)
│   │   │   ├── repositories/ # Data access layer
│   │   │   └── session.py    # Async + sync DB sessions
│   │   ├── engines/
│   │   │   ├── fundamental/  # Piotroski F-Score, Altman Z, sector scoring
│   │   │   ├── technical/    # RSI, MACD, Bollinger, ADX, Supertrend, Ichimoku
│   │   │   ├── scoring/      # Weighted composite scorer
│   │   │   ├── sentiment/    # News & announcement analysis
│   │   │   ├── risk/         # VaR, CVaR, position limits, 8 hard gates
│   │   │   ├── prediction/   # ML prediction engine
│   │   │   └── quant/        # Multi-factor model, regime detection
│   │   ├── portfolio/        # Indian trading costs, paper broker, backtesting
│   │   ├── config.py         # Pydantic settings with validation
│   │   └── main.py           # FastAPI app entry point
│   ├── migrations/           # Alembic database migrations
│   ├── alembic.ini
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   ├── app/                  # Next.js App Router pages
│   │   ├── page.tsx          # Dashboard overview
│   │   ├── market-scanner/   # Multi-filter stock scanner
│   │   ├── stock-analysis/   # Deep stock analysis
│   │   ├── portfolio/        # Holdings & P&L
│   │   ├── risk-centre/      # Risk monitoring
│   │   ├── approvals/        # Trade approval workflow
│   │   └── assistant/        # AI research chat
│   ├── components/           # Reusable UI components
│   ├── services/             # API client
│   └── Dockerfile
├── ml/
│   ├── features/             # Feature engineering (50+ features)
│   └── training/             # Model training (RF, XGBoost)
├── tests/                    # pytest test suite
├── scripts/                  # Database init scripts
├── docker-compose.yml
├── pyproject.toml
└── README.md
```

## Analysis Engines

### Composite Score Formula

$$S = 0.30F + 0.25T + 0.20M + 0.10N + 0.15R$$

| Weight | Engine | What It Evaluates |
|--------|--------|-------------------|
| 30% | **Fundamental (F)** | ROE, ROCE, P/E, D/E, Piotroski, Altman Z |
| 25% | **Technical (T)** | RSI, MACD, SMA/EMA, Bollinger, ADX, Supertrend |
| 20% | **ML Prediction (M)** | XGBoost/Random Forest probability of outperformance |
| 10% | **Sentiment (N)** | News & corporate announcement classification |
| 15% | **Risk Quality (R)** | Portfolio fit, liquidity, correlation, drawdown |

### Decision Thresholds

| Score | Decision |
|-------|----------|
| 80–100 | Strong candidate |
| 65–79 | Potential buy / watchlist |
| 45–64 | Hold / watch |
| 25–44 | Weak candidate |
| 0–24 | Avoid / review for exit |

### Hard Vetoes (override any score)

- Risk engine failure → automatic HOLD
- Missing critical data → degraded confidence
- Major negative corporate event → AVOID
- Circuit limit hit → WAIT

## Risk Management

The risk engine operates **independently** and can reject any trade:

| Gate | Limit |
|------|-------|
| Max risk per position | 0.5% of capital |
| Max single stock allocation | 20% |
| Max sector exposure | 35% |
| Max portfolio drawdown | 5% |
| Min cash reserve | 10% |
| Leverage | Disabled |
| Short selling | Disabled |

### Indian Trading Costs (fully modelled)

| Charge | Rate |
|--------|------|
| STT (sell delivery) | 0.1% |
| Exchange transaction charges | 0.00345% |
| SEBI turnover fee | 0.0001% |
| GST | 18% on (brokerage + exchange + SEBI) |
| Stamp duty (buy) | 0.015% |

## API Documentation

With the backend running, visit:

- **Swagger UI**: [http://localhost:8000/docs](http://localhost:8000/docs)
- **ReDoc**: [http://localhost:8000/redoc](http://localhost:8000/redoc)
- **Health Check**: [http://localhost:8000/health](http://localhost:8000/health)

### Key Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/auth/register` | Create account |
| POST | `/api/v1/auth/login` | Get JWT tokens |
| GET | `/api/v1/market/overview` | Market summary |
| GET | `/api/v1/analysis/{symbol}` | Full stock analysis |
| GET | `/api/v1/scanner` | Multi-filter stock scanner |
| GET/POST | `/api/v1/portfolios` | Portfolio management |
| GET | `/api/v1/proposals` | Pending trade proposals |
| POST | `/api/v1/proposals/{id}/approve` | Approve a trade |
| GET | `/api/v1/risk/report` | Portfolio risk report |

## Configuration

All settings are in `.env` (see `.env.example`):

```env
# Core
APP_ENV=development
SECRET_KEY=your-64-char-random-string

# Database
DATABASE_URL=postgresql+asyncpg://arthnex:arthnex_dev@localhost:5432/arthnex_db

# Trading
TRADING_MODE=PAPER
INITIAL_CAPITAL=5000

# Data
YFINANCE_ENABLED=true

# AI Assistant (optional)
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=llama3.1:8b
```

## Development

```bash
# Run tests
pytest tests/ -v

# Lint
ruff check backend/ ml/

# Type check
mypy backend/

# Format
ruff format backend/ ml/
```

## Disclaimer

> **This software is for educational and research purposes only.**
>
> - It does not constitute financial advice
> - Past performance does not guarantee future results
> - Always consult a SEBI-registered investment advisor
> - The developers are not responsible for any financial losses
> - Paper trading mode is enforced — live trading requires regulatory compliance

## License

MIT
