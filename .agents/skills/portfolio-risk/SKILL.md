---
name: portfolio-risk
description: >-
  Deterministic position sizing, capital allocation, sector/concentration
  limits, portfolio VaR/CVaR/drawdown monitoring, liquidity checks, and
  human-approved paper trade validation. Activate when editing risk gates,
  position sizing, portfolio accounting, or proposal approval workflows.
---

# Portfolio Risk Specialist

Enforce independent capital protection and whole-share risk limits on `INR 5,000` initial capital in `PAPER` mode.

## Scope & Existing Modules

- [engine.py](../../backend/app/engines/risk/engine.py) — `RiskEngine` (8 hard trade gates + `compute_portfolio_risk`).
- [manager.py](../../backend/app/portfolio/manager.py) — `PositionSizer` (`fixed_fractional`, `volatility_based`), `PaperBroker`.
- [proposals.py](../../backend/app/api/proposals.py), [RISK_POLICY.md](../../docs/RISK_POLICY.md).

## Execution Requirements

1. **Independent Veto Power:** Risk validation must run independently of composite/ML scores and reject any trade violating drawdown, risk-per-position (`0.5%`), stock cap (`20%`), sector cap (`35%`), cash reserve (`10%`), data staleness, or liquidity limits.
2. **Whole-Share & Capital Realism:** Account for integer share quantities on NSE/BSE and minimum viable position sizes given ₹5,000 capital.
3. **Human Approval & Revalidation:** Proposals expire, must pass `RiskEngine.validate_trade()` again at approval/execution time, and require explicit user approval before simulated execution.
4. **Verification:** Test all pass/reject boundary cases in [test_risk_and_validation.py](../../tests/test_risk_and_validation.py).
