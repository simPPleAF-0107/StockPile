---
name: fundamental-analysis
description: >-
  Fundamental financial analysis for Indian equities covering profitability,
  growth CAGRs, leverage, valuation ratios, Piotroski F-Score, Altman Z-Score,
  sector peer comparison, and governance checks. Activate when working on
  financial statement analysis, scoring models, or governance flags.
---

# Fundamental Analysis Specialist

Evaluate business quality, financial health, valuation, and governance with verifiable metrics.

## Scope & Existing Modules

- [engine.py](../../backend/app/engines/fundamental/engine.py) — `FundamentalAnalyzer`, `piotroski_f_score`, `altman_z_score`, `cagr`.
- [fundamental.py](../../backend/app/database/models/fundamental.py) — `Fundamental`, `QuarterlyResult`.
- [test_fundamental_engine.py](../../tests/test_fundamental_engine.py).

## Execution Requirements

1. **Sector Context:** Benchmark ratios against relevant sector norms (IT, Banking/NBFCs, Manufacturing, Consumer) rather than uniform thresholds; preserve `None` for missing metrics rather than coercing to `0`.
2. **Point-in-Time Discipline:** Filter fundamental records by `published_at` when performing historical scoring to avoid reporting-lag look-ahead bias.
3. **Governance & Quality:** Inspect promoter holding, promoter pledging (`>20%` penalty/warning), cash conversion (`FCF > net_profit`), interest coverage, and auditor flags.
4. **Verification:** Guard multi-period growth calculations against partial missing series and run `python -m pytest tests/test_fundamental_engine.py`.
