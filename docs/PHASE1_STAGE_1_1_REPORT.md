# Phase 1 Stage 1.1 Report — Point-in-Time Historical Market Data & Universe

**Date:** 2026-11-28  
**Migration Revision:** `4adebb6a26ed` *(revises `2503e1eb9769`; applied and round-trip verified on `stockpile_test_db` ONLY; `stockpile_db` intentionally untouched at `2503e1eb9769` awaiting explicit post-acceptance authorization)*  
**Independent QA Verdict:** **`APPROVED`** (`qa-security-engineer`, `0` remaining `CRITICAL`/`HIGH`/`MEDIUM`/`LOW` findings)

---

## 1. Executive Summary & Architectural Deliverables

Stage 1.1 established StockPile's survivorship-aware historical instrument universe, half-open index constituent interval tracking, hardened raw OHLCV/market-microstructure validation, deterministic SHA-256 batch provenance ledger, offline synthetic and local CSV adapters, and authenticated `/api/v1/data/batches` API route without enabling external market-data fetches or introducing Stage 1.2+ functionality.

Implemented capabilities:
1. **Survivorship-Aware Instrument Lifecycle ([instrument.py](file:///d:/Projects/StockPile/backend/app/database/models/instrument.py), [universe.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/universe.py)):** Added `ListingStatus` (`ACTIVE`, `DELISTED`, `SUSPENDED`, `MERGED`), `listed_date`, `delisted_date`, `is_synthetic`, and `ck_instruments_delisted_after_listed`. Point-in-time eligibility (`is_instrument_eligible_on_date` and `historical_eligibility_clause`) includes an instrument on `listed_date`, preserves eligibility **through `delisted_date` inclusive**, excludes it strictly after `delisted_date` (even if current status is `DELISTED`/`MERGED`), excludes undated `DELISTED`/`MERGED` rows, and filters `is_synthetic=True` out unless explicitly requested.
2. **DB-Enforced Non-Overlapping Index Membership (`IndexConstituent`):** Adopted half-open `[effective_from, effective_to)` semantics with exact `Decimal` weights (`Numeric(8, 4)`), biconditional provenance-tier consistency checks, PostgreSQL `btree_gist` exclusion constraint `excl_index_constituents_no_overlap` (`daterange(effective_from, effective_to, '[)') WITH &&`), and matching transactional interval validation inside `ingest_index_constituents`.
3. **Decimal Precision & Hardened OHLCV Validation ([market_data.py](file:///d:/Projects/StockPile/backend/app/database/models/market_data.py), [validators.py](file:///d:/Projects/StockPile/backend/app/data/validation/validators.py), [price_loader.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/price_loader.py), [index_loader.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/index_loader.py)):** Preserved raw unadjusted OHLCV (`adjusted_close=None` preserved when absent), added `turnover_inr` (`Numeric(20, 2)`), `deliverable_pct` (`Numeric(6, 2)`), `upper_circuit`/`lower_circuit` (`Numeric(16, 4)`), `is_suspended`, and `is_synthetic`, converted ingestion storage cleanly via `Decimal(..., ROUND_HALF_UP)`, added `CHECK` constraints across OHLC envelopes/circuits/deliverable range/non-negative volume, and rejected Python/NumPy booleans (`bool | np.bool_`), `NaN`/`Inf`, fractional volume, and malformed metadata inside `OHLCVValidator`.
4. **Deterministic Batch Provenance (`IngestionBatch`, [batches.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/batches.py)):** Enforced `(dataset_type, source, checksum_sha256)` uniqueness, biconditional `provenance_tier` (`synthetic`, `local_unverified`, `official_feed`) consistency checks, 64-char SHA-256 hex format check, BOM-stripped canonical CSV hashing, per-instrument OHLCV batch checksum scoping (`ingest_ohlcv_csv_batch`), per-index slicing (`ingest_constituents_csv_batch`, `ingest_index_ohlcv_csv_batch`), and recursive scrubbing of paths/secrets in metadata (`sanitize_batch_metadata`).
5. **Offline Provider Contracts & Adapters ([base.py](file:///d:/Projects/StockPile/backend/app/data/providers/base.py), [synthetic.py](file:///d:/Projects/StockPile/backend/app/data/providers/synthetic.py), [local_csv.py](file:///d:/Projects/StockPile/backend/app/data/providers/local_csv.py), [csv_loader.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/csv_loader.py)):** Added `HistoricalUniverseProvider`, `IndexMembershipProvider`, and `CorporateActionProvider` (empty contract schema only; adjustments deferred to Stage 1.2); added offline deterministic `SyntheticResearchProvider` (`is_synthetic=True, is_official_feed=False, provenance_tier="synthetic"`) and `LocalCSVDataProvider` (`is_official_feed=False, provenance_tier="local_unverified"`) with strict row/Decimal precision validation.
6. **API Endpoint ([data.py](file:///d:/Projects/StockPile/backend/app/api/data.py), [schemas.py](file:///d:/Projects/StockPile/backend/app/api/schemas.py), [main.py](file:///d:/Projects/StockPile/backend/app/main.py)):** Mounted authenticated `GET /api/v1/data/batches` with strict `422` parameter validation (including blank `source` rejection), pagination (`limit` `1..200`, `offset >= 0`), recursive metadata sanitization, and generic `500` `SQLAlchemyError` handling.

---

## 2. Exact Modified & Created Files

| File | Action | Purpose |
| :--- | :--- | :--- |
| [instrument.py](file:///d:/Projects/StockPile/backend/app/database/models/instrument.py) | Modified | Added `ListingStatus`, lifecycle/synthetic columns, `IndexConstituent`, and `excl_index_constituents_no_overlap` GiST exclusion constraint |
| [market_data.py](file:///d:/Projects/StockPile/backend/app/database/models/market_data.py) | Modified | Added Stage 1.1 `MarketPrice`/`MarketIndex` provenance/circuit fields + `CHECK`s and `IngestionBatch` model |
| [models/\_\_init\_\_.py](file:///d:/Projects/StockPile/backend/app/database/models/__init__.py) | Modified | Exported `ListingStatus`, `IndexConstituent`, `IngestionBatch` |
| [4adebb6a26ed_stage11_historical_data_and_universe.py](file:///d:/Projects/StockPile/backend/migrations/versions/4adebb6a26ed_stage11_historical_data_and_universe.py) | Created | Alembic upgrade/downgrade from `2503e1eb9769` (`btree_gist`, `listing_status_enum`, tables, `CHECK` & exclusion constraints) |
| [base.py](file:///d:/Projects/StockPile/backend/app/data/providers/base.py) | Modified | Added `HistoricalUniverseProvider`, `IndexMembershipProvider`, `CorporateActionProvider`, `ProviderInfo` provenance fields |
| [synthetic.py](file:///d:/Projects/StockPile/backend/app/data/providers/synthetic.py) | Created | Offline deterministic `SyntheticResearchProvider` (`is_synthetic=True, is_official_feed=False`) |
| [local_csv.py](file:///d:/Projects/StockPile/backend/app/data/providers/local_csv.py) | Created | Offline `LocalCSVDataProvider` (`local_unverified`, `is_official_feed=False`) |
| [validators.py](file:///d:/Projects/StockPile/backend/app/data/validation/validators.py) | Modified | Rejected Python/`np.bool_` booleans, non-finite `NaN`/`Inf`, fractional volume, and invalid optional OHLCV metadata |
| [instrument_loader.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/instrument_loader.py) | Modified | Added lifecycle (`listing_status`, `listed_date`, `delisted_date`, `is_synthetic`) support cleanly in `ingest_instruments` |
| [price_loader.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/price_loader.py) | Modified | Exact `Decimal(..., ROUND_HALF_UP)` storage + Stage 1.1 `MarketPrice` columns |
| [index_loader.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/index_loader.py) | Modified | Exact `Decimal` storage + `is_synthetic` support in `ingest_index_ohlcv` |
| [csv_loader.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/csv_loader.py) | Created | Strict schema/Decimal/date/boolean CSV parsers + BOM-normalized `compute_csv_sha256` |
| [universe.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/universe.py) | Created | Survivorship-aware historical eligibility queries & overlap-safe `ingest_index_constituents` |
| [batches.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/batches.py) | Created | Canonical SHA-256 batch idempotency coordinator & recursive metadata sanitization |
| [data.py](file:///d:/Projects/StockPile/backend/app/api/data.py) | Created | Authenticated `GET /api/v1/data/batches` router |
| [schemas.py](file:///d:/Projects/StockPile/backend/app/api/schemas.py) & [main.py](file:///d:/Projects/StockPile/backend/app/main.py) | Modified | Added `IngestionBatchResponse`/`IngestionBatchListResponse` and registered `data_router` |
| [test_stage11_historical_data.py](file:///d:/Projects/StockPile/tests/test_stage11_historical_data.py) | Created | `12` comprehensive unit, PostgreSQL, and API tests for Stage 1.1 invariants & regressions |
| [test_paper_trading_and_stage05.py](file:///d:/Projects/StockPile/tests/test_paper_trading_and_stage05.py) | Modified | Updated `4` synthetic test-price fixture mutations (`high >= close` `Decimal`) to satisfy `ck_market_prices_ohlc_envelope` |

---

## 3. Migration, Database Integrity & Provider Boundary Verification

### 3.1 Alembic Round-Trip (`stockpile_test_db` ONLY)
Using `ALEMBIC_DATABASE_URL="postgresql+psycopg2://stockpile:stockpile@127.0.0.1:5432/stockpile_test_db"`:
1. `alembic upgrade head` (`2503e1eb9769 -> 4adebb6a26ed`): succeeded (`27` tables, all `CHECK`, `UNIQUE`, and `excl_index_constituents_no_overlap` constraints verified in `pg_constraint`).
2. `alembic downgrade 2503e1eb9769`: succeeded cleanly (`listing_status_enum` dropped, all Stage 1.1 constraints/columns/tables reverted).
3. `alembic upgrade head`: succeeded cleanly.
4. `alembic current` -> `4adebb6a26ed (head)`; `alembic check` -> `No new upgrade operations detected.`

### 3.2 PostgreSQL Isolation & Zero-Leak Audit
- **`stockpile_test_db`:** `total_tables = 27`, `domain_tables = 26`, `alembic_version = 4adebb6a26ed`, `non_zero_rows = {}` (`0` leaked test rows).
- **`stockpile_db`:** `total_tables = 25`, `domain_tables = 24`, `alembic_version = 2503e1eb9769`, `non_zero_rows = {}` (**untouched** — awaiting separate authorization before migrating `stockpile_db`).
- **`stockpile` and `munchly`:** Completely untouched (`numbackends=0`).

### 3.3 Provider & Safety Invariants Verified
- `settings.trading_mode.value == "PAPER"` (`LIVE` rejected via `ValidationError`).
- `settings.analysis_allow_provider_fallback is False`; `settings.is_external_provider_permitted is False`; `Environment.PRODUCTION` blocks external feeds unconditionally.
- `SyntheticResearchProvider` strictly sets `is_synthetic=True`, `is_official_feed=False`, `provenance_tier="synthetic"`; `LocalCSVDataProvider` strictly defaults `is_official_feed=False`, `provenance_tier="local_unverified"`. Zero external HTTP calls made.

---

## 4. Verification Execution Results

| Verification Check | Scope | Exit | Exact Observed Result |
| :--- | :--- | :---: | :--- |
| `.\.venv\Scripts\python.exe -m ruff check <19 Stage 1.1 files>` | Modified/created Stage 1.1 + adjusted Stage 0.5 tests | `0` | `All checks passed!` |
| `.\.venv\Scripts\python.exe -m mypy --explicit-package-bases --follow-imports=silent <15/16 Stage 1.1 modules>` | Backend Stage 1.1 + `main.py` | `0` | `Success: no issues found` (`15` source files in main run; `16` including models/__init__ verified by QA) |
| `.\.venv\Scripts\python.exe -m compileall -q backend ml tests` | Full Python tree | `0` | Clean bytecode compilation |
| `.\.venv\Scripts\python.exe -m pytest tests/ -v` | Core suite (`147` Phase 0 + `12` Stage 1.1) | `0` | **`159 passed`** (`14.37s` QA re-verification / `20.22s` implementation run; `0` failed, `0` skipped) |
| `alembic current` & `alembic check` | `stockpile_test_db` | `0` | `4adebb6a26ed (head)`; `No new upgrade operations detected.` |
| PostgreSQL row & constraint query | `stockpile_db`, `stockpile_test_db` | `0` | Zero leaked rows; all constraints & `btree_gist` active on `stockpile_test_db` |

---

## 5. Independent Read-Only QA Audit (`qa-security-engineer`)

- **Pass 1 (`CHANGES_REQUIRED`):** Initial audit identified `2` `MEDIUM` bugs (`ingest_ohlcv_csv_batch` cross-instrument checksum collision; `np.bool_` escaping `OHLCVValidator`), `5` `LOW` bugs (one-way tier `CHECK` constraint; `LocalCSVDataProvider` undated `DELISTED`/`MERGED` omission; uncaught >28-digit `InvalidOperation` in `_parse_decimal_strict`; non-recursive list metadata sanitization; blank `?source=%20%20` filter bypass), and `3` `INFO` notes (case normalization in `index_loader.py`, `datetime` subclass check in `universe.py`, BOM hash asymmetry).
- **Pass 2 (`APPROVED`):** All `#1–#7`, `#9`, and `#10` findings were fixed, covered by new regression assertions in [test_stage11_historical_data.py](file:///d:/Projects/StockPile/tests/test_stage11_historical_data.py), round-trip re-migrated on `stockpile_test_db`, and independently re-verified by `qa-security-engineer` (`7b3c03ae-ed4a-483f-8147-6dced4e49654`) -> **`APPROVED`** with **`0` remaining `CRITICAL`/`HIGH`/`MEDIUM`/`LOW` findings**.
  - **Remaining `INFO` note:** `index_loader.py` retains `index_name.strip()` without `.upper()` intentionally for Phase 0 caller compatibility.

---

## 6. Unresolved Items & Strictly Deferred Scope

- **`stockpile_db` Migration Pending Authorization:** `stockpile_db` remains on `2503e1eb9769` (`0` rows) per Stage 1.1 safety instructions until explicitly authorized.
- **Docker Build/Boot Validation:** `docker` CLI/daemon remains absent on this Windows host; container validation remains deferred.
- **Deferred Stages (`Stage 1.2+` untouched):** Corporate-action mathematical adjustments (`splits`/`bonus`/`dividends`), fundamental restatement revisions, backtesting simulation, factor research, market regime persistence, multi-stock ML training/promotion, portfolio optimization, and new research UI pages remain strictly untouched pending authorization for **Stage 1.2**.
