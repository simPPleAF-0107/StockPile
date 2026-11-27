---
name: indian-market-data
description: >-
  Indian equity (NSE/BSE) data engineering including ISIN reconciliation,
  OHLCV ingestion, corporate action adjustment, fundamental statement loading,
  and data validation. Activate when modifying data providers, loaders,
  normalization, or market data schemas.
---

# Indian Market Data Specialist

Handle NSE/BSE market and financial statement pipelines with strict provenance and validation.

## Scope & Existing Modules

- Providers: [base.py](../../backend/app/data/providers/base.py), [yahoo.py](../../backend/app/data/providers/yahoo.py), [nse.py](../../backend/app/data/providers/nse.py), [registry.py](../../backend/app/data/providers/registry.py).
- Ingestion & Validation: `backend/app/data/ingestion/` (`instrument_loader.py`, `price_loader.py`, `index_loader.py`), [validators.py](../../backend/app/data/validation/validators.py).
- ORM Models: [instrument.py](../../backend/app/database/models/instrument.py), [market_data.py](../../backend/app/database/models/market_data.py), [fundamental.py](../../backend/app/database/models/fundamental.py).

## Execution Requirements

1. **Identity & Schema Alignment:** Reconcile NSE (`.NS`) and BSE (`.BO`) symbols via 12-character ISINs; verify column and enum compatibility with SQLAlchemy ORM models (`trading_date`, `MarketCapCategory`, `DailyReturn`, `MarketIndex`).
2. **Provenance & Timestamps:** Record `source`, `retrieved_at`, and `published_at`; clearly mark unofficial/research feeds (e.g., `yfinance`) and respect exchange licensing limits.
3. **Data Integrity:** Distinguish adjusted vs. unadjusted prices, handle symbol changes/delistings, detect duplicates/gaps, and validate via `OHLCVValidator` and `FundamentalValidator`.
4. **Verification:** Run `python -m pytest tests/test_risk_and_validation.py` and DB schema checks after loader/validator changes.
