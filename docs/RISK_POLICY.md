# StockPile — Risk Management & Execution Safety Policy

## 1. Core Mandate

StockPile protects capital first. The `RiskEngine` (`backend/app/engines/risk/engine.py`) is **strictly independent** of technical, fundamental, sentiment, and ML scores and retains unconditional veto power over every trade proposal.

> **Disclaimer:** StockPile is an educational/research investment intelligence platform with optional paper-trading validation. It does not constitute SEBI-registered investment advice and never promises or guarantees returns.

## 2. Capital & Mode Constraints (`backend/app/config.py`)

| Parameter | Enforced Value | Policy |
| :--- | :--- | :--- |
| `TRADING_MODE` | `PAPER` | `LIVE` mode raises `ValueError` in configuration validator |
| `INITIAL_CAPITAL` | `INR 5,000` | Currency `INR`; whole-share integer equity sizing only |
| `LEVERAGE_ENABLED` | `false` | Margin, F&O derivatives, and intraday leverage forbidden |
| `SHORT_SELLING_ENABLED` | `false` | Automatic short selling disabled |

## 3. Eight Hard Pre-Trade Gates (`RiskEngine.validate_trade`)

A trade fails risk validation if **any** hard gate fails:

1. **Suspension Gate:** Rejects suspended instruments (`is_suspended == True`).
2. **Data Freshness Gate:** Rejects data older than 2 trading days (`data_age_days > 2`).
3. **Position Risk Gate:** `(abs(entry - stop_loss) * quantity) / portfolio_value <= 0.5%`.
4. **Single-Stock Concentration Gate:** `(existing_stock_value + proposed_value) / portfolio_value <= 20.0%`.
5. **Sector Exposure Gate:** `(existing_sector_value + proposed_value) / portfolio_value <= 35.0%`.
6. **Portfolio Drawdown Kill Switch:** Halts all new buy proposals when `abs(current_drawdown) > 5.0%`.
7. **Cash Reserve Gate:** Trade value must fit within `cash_balance - (0.10 * portfolio_value)` (`10%` cash buffer preserved).
8. **Liquidity Gate:** Rejects when `avg_daily_volume < 10,000` shares (when checked); warns if order quantity exceeds `1%` of average daily volume.

## 4. Portfolio Sizing & Monitoring

- **Position Sizing (`PositionSizer`):** Fixed-fractional (`risk_budget / |entry - stop|`) and ATR volatility-based sizing, floored to whole shares, bounded by stock cap, cash cap, and `₹500` minimum position size.
- **Portfolio Risk Metrics (`compute_portfolio_risk`):** Tracks sector exposure %, Herfindahl concentration index, top-1 / top-3 holding weights, annualized volatility, historical 95%/99% VaR, 95% CVaR, Sharpe/Sortino ratios, max/current drawdown, and Nifty 50 Beta.

## 5. Human Approval & LLM Boundaries

- All AI/automated trade proposals start as `PENDING`, carry an expiration (`expires_at`, 2 days default in `proposals.py`), and log state transitions (`PROPOSAL_CREATED`, `PROPOSAL_APPROVED`, `PROPOSAL_REJECTED`) to `AuditLog`.
- An LLM must **never** place orders directly, disable or alter risk parameters, calculate final quantities without `PositionSizer`/`RiskEngine`, or bypass human approval.
- Before final execution is wired to `PaperBroker`, expired proposals must be rejected and surviving proposals must pass live price, cash, and `RiskEngine.validate_trade()` revalidation.
