# StockPile — Phase 0 Stage 0.2 Report: Database & Ingestion Integrity

**Date:** 2026-11-28  
**Status:** Complete (Ready for Stage 0.3 Review; Stage 0.3 Not Started)  
**Target Databases:** PostgreSQL 18.6 (`stockpile_db` & `stockpile_test_db`, role `stockpile`)  
**Migration Revision:** `52711de87331` (`initial_schema`, `head`)  
**Operating Mode:** `PAPER` only (`INR 5,000` initial capital)

---

## 1. Executive Summary

Stage 0.2 audited the full ORM schema (`24` domain tables across 12 model modules + `alembic_version`), resolved ORM-to-ingestion mismatches, generated and verified the initial Alembic PostgreSQL migration, hardened `OHLCVValidator`, eliminated ISIN fabrication and silent metric fallbacks in the data loaders, and added deterministic synthetic PostgreSQL integration and rollback tests.

All post-edit checks pass cleanly:
- **Test suite:** `85 passed in 1.48s` (`73` existing core engine/risk/validation tests + `12` new Stage 0.2 unit and `stockpile_test_db` integration tests)
- **Lint (`ruff check`):** `All checks passed!` across all 11 touched backend/migration/test Python files
- **Compilation (`compileall`):** `COMPILEALL_OK`; FastAPI app imports with `34` routes
- **Migration parity (`alembic check`):** `No new upgrade operations detected.` on both `stockpile_test_db` and `stockpile_db`

---

## 2. ORM Schema Audit & Minimal Fixes

Reflection across `Base.metadata.tables` verified all **24 tables**, numeric precision (`NUMERIC(16,4)` prices, `NUMERIC(20,2)` capital/P&L/revenue, `NUMERIC(12,6)` returns/MACD, `NUMERIC(12,4)` charges/EPS, `NUMERIC(8,4)`/`(10,4)` ratios), foreign keys, and **zero** timezone-naive `DateTime` columns.

Targeted ORM alignment edits applied:
1. [analysis.py](file:///d:/Projects/StockPile/backend/app/database/models/analysis.py#L26-L33): Extended `Decision` enum with `STRONG_BUY` and `INSUFFICIENT_EVIDENCE` (matching `CompositeScorer`).
2. [market_data.py](file:///d:/Projects/StockPile/backend/app/database/models/market_data.py#L76-L90): Added `source` (`String(32)`) and `retrieved_at` (`DateTime(timezone=True)`) provenance columns to `MarketIndex`.
3. [instrument.py](file:///d:/Projects/StockPile/backend/app/database/models/instrument.py#L64-L67): Upgraded `ix_exchange_symbol` on `ExchangeListing` (`exchange`, `symbol`) to `unique=True` while preserving `uq_instrument_exchange` (`instrument_id`, `exchange`).
4. [trading.py](file:///d:/Projects/StockPile/backend/app/database/models/trading.py#L136-L144): Added `sebi_fee` (`Numeric(12, 4)`, default `0`) to `Trade` to align with `IndianTradingCosts`.

---

## 3. Alembic Migration Setup & Lifecycle Verification

- [alembic.ini](file:///d:/Projects/StockPile/backend/alembic.ini): Updated `script_location = %(here)s/migrations` and `prepend_sys_path = %(here)s/..` so Alembic executes reliably from both the repository root and `backend/`.
- [env.py](file:///d:/Projects/StockPile/backend/migrations/env.py): Added `get_database_url()` supporting `ALEMBIC_DATABASE_URL` env override without passing URLs/credentials through Python `configparser` (preventing `%`-interpolation errors on URL-encoded passwords) and enabled `compare_type=True`.
- [52711de87331_initial_schema.py](file:///d:/Projects/StockPile/backend/migrations/versions/52711de87331_initial_schema.py): Generated and inspected DDL for all **24 tables** and **7 PostgreSQL enum types** (`decision_enum`, `exchange_enum`, `market_cap_category_enum`, `order_status_enum`, `proposal_status_enum`, `side_enum`, `trading_mode_enum`), adding explicit `.drop(bind, checkfirst=True)` cleanup of all 7 enum types in `downgrade()`.

Verified lifecycle results:
- **`stockpile_test_db`:** `upgrade head` (24 domain tables + `alembic_version`, 7 enums) -> `downgrade base` (`tables=['alembic_version']`, `enums=[]`) -> `upgrade head` (24 domain tables + 7 enums) -> `alembic check` (`No new upgrade operations detected.`).
- **`stockpile_db` (non-destructive only):** Upgraded from `[]` -> `52711de87331 (head)` (24 domain tables + `alembic_version`, 7 enums) -> `alembic check` (`No new upgrade operations detected.`). Both DBs retain `0` seeded market/instrument rows.

---

## 4. Validation & Ingestion Integrity Fixes

- [validators.py](file:///d:/Projects/StockPile/backend/app/data/validation/validators.py):
  - Hardened `OHLCVValidator.validate(df, *, require_volume=True)` so non-positive / below-`MIN_PRICE` prices, OHLC range violations (`high < open/close` or `low > open/close`), `high < low`, non-numeric/null values, and invalid/duplicate dates record explicit `errors`, update `invalid_mask`, and fail `result.valid`.
  - Cast `records_invalid` and `records_valid` to native Python `int` (avoiding `np.int64` JSON serialization errors) and specified `pct_change(fill_method=None)` to remove the pandas FutureWarning.
- [instrument_loader.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/instrument_loader.py):
  - Added strict 12-character ISO 6166 format validation (`normalize_isin` / `is_valid_isin`, regex `^[A-Z]{2}[A-Z0-9]{9}[0-9]$`) and completely removed fabricated `INE-{symbol}` / `NSE-{symbol}` fallbacks.
  - Fixed `classify_market_cap` to return `MarketCapCategory.LARGE/MID/SMALL/MICRO` and `None` when market cap is missing or non-positive.
  - Preserved all exchange series (`EQ`, `BE`, `SM`, etc.) in `ExchangeListing.segment` instead of filtering out non-`EQ` series or passing a nonexistent `series` column.
  - Extracted session-injected `ingest_instruments(session, records, *, fail_on_error=False)` and `parse_nse_equity_csv()` supporting dual NSE/BSE listings, symbol-conflict rejection, and idempotent reruns inside caller-managed transactions.
- [price_loader.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/price_loader.py):
  - Fixed `MarketPrice.trading_date` references (`incremental_update` included), enforced explicit `source` + timezone-aware UTC `retrieved_at`, preserved `adjusted_close=None` when unavailable (never copying unadjusted `close`), validated DataFrames via `OHLCVValidator`, and implemented session-injected `ingest_ohlcv()` and `compute_daily_returns()` (converting `Decimal` closes cleanly to `float` and computing `DailyReturn.return_1d/5d/20d/60d` on `DailyReturn.date`, keeping insufficient lookbacks as `None`).
- [index_loader.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/index_loader.py):
  - Fixed `MarketIndex.name` and `date` mappings, preserved nullable `volume=None` without silently writing `0`, enforced `source` + UTC `retrieved_at`, validated via `OHLCVValidator(..., require_volume=False)`, and extracted `ingest_index_ohlcv()`.

---

## 5. Tests & Verification Evidence

New deterministic suite [test_ingestion_and_db.py](file:///d:/Projects/StockPile/tests/test_ingestion_and_db.py) (`12` tests) verified:
1. Valid ISIN normalization and rejection of missing/malformed/fabricated ISINs.
2. `classify_market_cap` `None` preservation and enum parity.
3. NSE CSV parsing preserving `EQ`/`BE`/`SM` series.
4. `OHLCVValidator` rejection of `<= 0` prices, OHLC range violations, nulls, and nullable-volume mode for indices.
5. Reflected PostgreSQL schema parity (`24` domain tables, `Decision`, `sebi_fee`, `MarketIndex` provenance).
6. Multi-series / dual-exchange instrument ingestion, missing-ISIN rejection, symbol-conflict rejection, and idempotent reruns.
7. OHLCV provenance enforcement, `adjusted_close` vs `close` separation (`None` preserved when absent), `Decimal` compatibility, and exact `1d`/`5d`/`20d`/`60d` `DailyReturn` computation.
8. Corrupt OHLCV rejection and missing provenance rejection.
9. Index OHLCV ingestion with `volume=None` preservation and idempotent reruns.
10. Full caller transaction rollback atomicity on mid-batch validation errors (`0` leaked rows).

Executed command outcomes after final code edit:
- `ruff check` (11 modified backend/migration/test Python files): `All checks passed!`
- `pytest tests/ -v --tb=short`: `85 passed in 1.48s` (`0` failures, `0` skipped)
- `compileall` (`backend/`, `tests/`): `COMPILEALL_OK`
- `import backend.app.main; from backend.app.api.schemas import *`: `ROUTES: 34`
- `alembic current` / `alembic check`: `52711de87331 (head)` / `No new upgrade operations detected.` on both `stockpile_test_db` and `stockpile_db`

---

## 6. Deferred Items / Next Stage

- Stage 0.2 intentionally left analytical engines, ML training, FastAPI routers, Dockerfiles, and Next.js frontend code untouched (`application logic outside Stage 0.2 scope unchanged`).
- **Next milestone (awaiting approval):** **Stage 0.3 — Engine & ML Financial Correctness** (fix `FundamentalAnalyzer` `years` edge case, `RiskEngine` weight alignment/cash/zero-volume liquidity checks, `supertrend()` initialization & `TechnicalScorer` mismatches, and ML calibration leakage/`252d` small-dataset `.dropna()` crash).
