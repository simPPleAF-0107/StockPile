---
name: backtesting-validation
description: >-
  Historical strategy simulation, next-session execution modeling, Indian
  statutory charges and slippage accounting, benchmark alpha comparison, and
  walk-forward performance metrics. Activate when building or auditing
  backtesting loops, execution simulation, or strategy evaluation reports.
---

# Backtesting Specialist

Simulate historical strategies realistically so backtest metrics reflect deployable reality.

## Scope & Existing Modules

- [manager.py](../../backend/app/portfolio/manager.py) — `IndianTradingCosts`, `PaperBroker`, `BacktestMetrics`.
- [backtest.py](../../backend/app/database/models/backtest.py) — `BacktestRun`, `BacktestTrade`.
- [RISK_POLICY.md](../../docs/RISK_POLICY.md).

## Execution Requirements

1. **Realistic Execution:** Compute signals up to close $t$ and simulate fills at next-session open ($t+1$) or realistic execution price with configured slippage, whole-share rounding, and sufficient cash constraints.
2. **Indian Cost Accounting:** Deduct brokerage, STT, exchange transaction charges, SEBI turnover fee, GST (18%), and stamp duty accurately per side.
3. **Bias Prevention:** Guard against look-ahead bias (use `published_at`), survivorship bias (include inactive/delisted instruments), and parameter overfitting (validate across walk-forward windows).
4. **Holistic Metrics:** Report CAGR, Sharpe, Sortino, Maximum Drawdown, Win Rate, Profit Factor, turnover, exposure, and Nifty 50 benchmark alpha—never declare success from raw return alone.
