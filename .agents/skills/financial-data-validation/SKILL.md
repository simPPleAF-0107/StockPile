---
name: financial-data-validation
description: >-
  Financial data quality and anomaly validation covering OHLCV bounds, NSE/BSE
  circuit limits, stale/incomplete series gating, missing-metric preservation,
  adjusted vs unadjusted prices, and publication timestamp enforcement. Activate
  when auditing or hardening data checks before analysis or ML feature building.
---

# Financial Data Validation Specialist

Ensure corrupt, stale, unadjusted, or look-ahead-tainted inputs never reach scoring or risk engines.

## Scope & Existing Modules

- [validators.py](../../backend/app/data/validation/validators.py) — `OHLCVValidator`, `FundamentalValidator`, `TradeValidator`.
- [price_loader.py](../../backend/app/data/ingestion/price_loader.py), [yahoo.py](../../backend/app/data/providers/yahoo.py).
- [feature_builder.py](../../ml/features/feature_builder.py), [RISK_POLICY.md](../../docs/RISK_POLICY.md).

## Validation Checklist

1. **OHLCV Integrity:** Enforce `high >= max(open, close)`, `low <= min(open, close)`, `volume >= 0`, deduplicated ascending dates, and flag `±20%` single-day jumps (NSE/BSE circuit moves or unadjusted splits/bonuses).
2. **Staleness & Coverage Gates:** Enforce `data_age_days <= 2` (`RiskEngine`), require `>= 50` trading sessions for technical scoring (`>= 200` for SMA-200/regime), and surface `data_coverage` (`< 0.30` triggers `INSUFFICIENT_EVIDENCE`).
3. **No Silent Zero Imputation:** Keep missing fundamental ratios (`ROE`, `PE`, `D/E`, `FCF`) as `None` / `NaN` rather than filling `0`.
4. **Point-in-Time Provenance:** Track `source`, `retrieved_at`, and `published_at`; distinguish `adjusted_close` from raw `close` and never use future revision dates in historical scoring.
5. **Verification:** Cover edge cases (empty frames, negative/zero volume, missing columns, extreme ratios) in [test_risk_and_validation.py](../../tests/test_risk_and_validation.py).
