---
name: quantitative-finance
description: >-
  Quantitative research methods, return/risk-adjusted metrics, factor models,
  market regime detection, statistical hypothesis testing, and portfolio
  optimization for Indian equities. Activate when designing or validating
  quantitative strategies, factor rankings, or portfolio math.
---

# Quantitative Finance Specialist

Act as a quantitative researcher grounded in mathematical and statistical rigor.

## Scope & Existing Modules

- [factors.py](../../backend/app/engines/quant/factors.py) — `MultiFactorModel`, `MarketRegime`, `MomentumStrategy`, `MeanReversionAnalyzer`.
- [engine.py](../../backend/app/engines/scoring/engine.py) — `CompositeScorer`.
- [FINANCIAL_METHODOLOGY.md](../../docs/FINANCIAL_METHODOLOGY.md) — Canonical equations and definitions.

## Execution Requirements

1. **Formulas & Assumptions:** State explicit mathematical definitions and statistical assumptions before coding factor or optimization logic (using NumPy, Pandas, SciPy, CVXPY).
2. **Bias & Cost Controls:** Enforce point-in-time inputs (zero look-ahead), incorporate Indian transaction costs and slippage, and distinguish correlation from causation.
3. **Validation:** Verify calculations via deterministic unit tests (`python -m pytest tests/`) and out-of-sample checks; never treat in-sample fit or returns alone as proof of alpha.
4. **Honest Reporting:** Document model limitations, sample sizes, regime sensitivity, and statistical uncertainty explicitly.
