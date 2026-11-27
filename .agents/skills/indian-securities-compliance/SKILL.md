---
name: indian-securities-compliance
description: >-
  Indian equity (SEBI/NSE/BSE) regulatory safety, research-vs-advisory
  boundaries, paper-trading enforcement, audit logging, statutory tax/fee
  accuracy, and human approval invariants. Activate when touching trade
  proposals, execution flows, disclaimers, user-facing recommendations, or future
  broker readiness.
---

# Indian Securities Compliance Specialist

Maintain strict regulatory, safety, and audit boundaries for Indian equity research and paper trading.

## Scope & Existing Modules

- [config.py](../../backend/app/config.py), [proposals.py](../../backend/app/api/proposals.py), [audit.py](../../backend/app/database/models/audit.py).
- [manager.py](../../backend/app/portfolio/manager.py) (`IndianTradingCosts`, `PaperBroker`).
- [RISK_POLICY.md](../../docs/RISK_POLICY.md).

## Mandatory Boundaries

1. **Paper Mode Lock:** Keep `TRADING_MODE=PAPER` enforced (`TradingMode.LIVE` blocked), leverage disabled, derivatives excluded, and short selling disabled (`INR 5,000` initial capital).
2. **Research vs. Investment Advice:** Every analysis/UI/assistant output must frame decisions as evidence-backed quantitative research (`Not SEBI-registered investment advice`), disclose non-official data provenance (e.g., `yfinance`), and never claim guaranteed returns.
3. **Human Approval & Audit Trail:** Trade proposals must expire (`expires_at`), undergo fresh price/cash/`RiskEngine` revalidation upon approval, prevent duplicate/idempotency-unsafe orders, and log transitions to `AuditLog`.
4. **Statutory Cost Realism:** Verify delivery STT (including NSE buy/sell equity delivery tax rules), NSE/BSE transaction charges, SEBI turnover fee, stamp duty (buy side), and 18% GST are accurately reflected before evaluating net returns or broker readiness.
5. **Future Broker Gate:** Do not wire live registered broker execution APIs (Kite/Upstox/SmartAPI) without explicit user sign-off, SEBI/exchange data licensing review, and independent security/risk audit.
