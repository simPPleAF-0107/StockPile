# Phase 1 Stage 1.2 Report — Corporate Actions & Point-in-Time Fundamental Filing Lineage

**Date:** 2026-11-30 *(Part A `4adebb6a26ed` migration & initial Stage 1.2 QA completed 2026-11-28; Stage 1.2 `58e28da1e0db` `stockpile_db` migration & Stage 1.2.1 defensive hardening completed 2026-11-30 — see [PHASE1_STAGE_1_2_1_REPORT.md](file:///d:/Projects/StockPile/docs/PHASE1_STAGE_1_2_1_REPORT.md))*  
**DB Revision (`stockpile_db` & `stockpile_test_db`):** `58e28da1e0db (head)` *(Stage 1.2 migration originally tested on `stockpile_test_db` ONLY in Stage 1.2, then authorized and applied post-backup `stockpile_db_4adebb6a26ed.dump` to `stockpile_db` alongside Stage 1.2.1 hardening)*  
**Stage 1.2 Migration Revision:** `58e28da1e0db` *(revises `4adebb6a26ed`)*  
**Independent QA Verdict:** **`APPROVED`** (`qa-security-engineer`, `0` `CRITICAL` / `HIGH` / `MEDIUM` findings; all `3` Stage 1.2 `LOW` defensive-hardening observations resolved and re-approved in Stage 1.2.1)

---

## 1. Part A — Stage 1.1 Migration on `stockpile_db`

Before Stage 1.2 implementation, Stage 1.1 migration `4adebb6a26ed` was applied strictly to `stockpile_db` under the authorized safeguards:
- **Pre-Migration Backup:** `C:\Users\lenovo\.gemini\antigravity\brain\6df8a704-a826-4242-8fac-9193394316ca\scratch\stockpile_db_2503e1eb9769.dump` (`80,272` bytes, `PGDMP` custom dump format, `220` TOC entries verified via `pg_restore.exe --list`).
- **Starting / Ending Revision:** Confirmed starting `alembic current = 2503e1eb9769` on `stockpile_db` (`stockpile@localhost:5432`), executed `alembic upgrade head` -> `4adebb6a26ed`, without resetting, truncating, or downgrading `stockpile_db`.
- **Verified Schema & Isolation:** `stockpile_db` holds `27` total tables (`26` domain tables + `alembic_version`), `btree_gist@1.8`, `excl_index_constituents_no_overlap`, and `0` rows across all domain tables (`nonzero={}`). Sibling databases `stockpile` (`0` tables, `alembic=None`) and `munchly` (zero active backends; `stockpile` role lacks table privileges) remain untouched.

---

## 2. Executive Summary & Stage 1.2 Deliverables

Stage 1.2 delivered verified corporate-action normalization, point-in-time market capitalization tracking, non-overwriting fundamental filing revisions, offline ingestion/provider extensions, authenticated corporate-actions inspection, and point-in-time warning discipline without enabling external network feeds or starting Stage 1.3+ work:

1. **Corporate Actions & MarketCap ORM + Migration (`58e28da1e0db` on `stockpile_test_db` ONLY):**
   - Added `CorporateActionType` (`SPLIT`, `BONUS`, `DIVIDEND`, `RIGHTS`, `MERGER`, `SYMBOL_CHANGE`), `CorporateAction` (`22` PostgreSQL `CHECK` constraints, `uq_corporate_actions_identity` on `(instrument_id, action_type, ex_date)`), and `MarketCapHistory` (`16` `CHECK` constraints, `uq_market_cap_history_instrument_date`) in [market_data.py](file:///d:/Projects/StockPile/backend/app/database/models/market_data.py) plus `Instrument` relationships in [instrument.py](file:///d:/Projects/StockPile/backend/app/database/models/instrument.py).
   - Evolved `Fundamental` in [fundamental.py](file:///d:/Projects/StockPile/backend/app/database/models/fundamental.py) with `filing_revision`, `is_consolidated`, `is_restated`, `is_synthetic`, `gross_profit`, `total_assets`, `current_assets`, `current_liabilities`, `long_term_debt`, `total_liabilities`, `retained_earnings`, `operating_cash_flow`, `shares_outstanding`, `source`, `retrieved_at`, `ix_fundamentals_instrument_period_rev` (`postgresql_nulls_not_distinct=True` across `(instrument_id, fiscal_year, fiscal_quarter, filing_revision, is_consolidated)` so annual `fiscal_quarter IS NULL` filings cannot duplicate silently), `ix_fundamentals_instrument_published`, and `CHECK` rules (`ck_fundamentals_published_after_period_end`, `ck_fundamentals_rev1_not_restated`, `ck_fundamentals_filing_revision_pos`, `ck_fundamentals_quarter_range`).
   - Packaged reversible Alembic revision [58e28da1e0db_stage12_corporate_actions_and_.py](file:///d:/Projects/StockPile/backend/migrations/versions/58e28da1e0db_stage12_corporate_actions_and_.py) (`corporate_action_type_enum` with `checkfirst=True` create/drop).

2. **Strictly Causal Backward Adjustment Engine ([normalization/](file:///d:/Projects/StockPile/backend/app/data/normalization/__init__.py)):**
   - [corporate_actions.py](file:///d:/Projects/StockPile/backend/app/data/normalization/corporate_actions.py): Strict ratio/bonus normalization (`R = ratio_numerator / ratio_denominator`, `bonus_terms_to_ratio`), duplicate/conflict rejection, and `compute_cash_dividend_payouts` (`ex_date_minus_one_holding-v1.0`) kept strictly separate from price adjustment factors.
   - [adjuster.py](file:///d:/Projects/StockPile/backend/app/data/normalization/adjuster.py): Computes $F_t(\tau) = \prod_{\tau < e_a \le t} (1 / R_a)$ in exact `Decimal` precision, preserves immutable `raw_open`..`raw_volume` columns, applies inverse split/bonus volume scaling (`raw_vols[i] / f_split`) preserving invariant adjusted turnover (`adjusted_turnover_inr`), separates `split_bonus_only` (default) from `total_return`, clamps OHLC envelopes safely, and fails closed on `RIGHTS`/`MERGER`.

3. **Point-in-Time MarketCap & Non-Overwriting Fundamentals ([ingestion/](file:///d:/Projects/StockPile/backend/app/data/ingestion/fundamental_loader.py)):**
   - [market_cap.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/market_cap.py): Exact `Decimal` (`ROUND_HALF_UP`) market capitalization calculation (`compute_market_cap_inr`), point-in-time snapshots without forward share backfill, and category classification.
   - [fundamental_loader.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/fundamental_loader.py): Append-only revision ingestion (`filing_revision`, `is_restated`, `is_consolidated`), standalone/consolidated separation, post-`15:30 IST` & non-trading-day effective publication shift via `IndianMarketCalendar.next_trading_day`, genuine `0.0` vs `None` preservation, and `select_point_in_time_fundamentals` excluding `published_at IS NULL` and `is_synthetic=True` by default while emitting explicit `NON_PIT_LEGACY_ROW` / `SYNTHETIC_FUNDAMENTAL_DATA` warnings when opted in.
   - [analysis_service.py](file:///d:/Projects/StockPile/backend/app/services/analysis_service.py): Wired `_load_db_fundamentals_with_warnings` and point-in-time return/price windows on `reference_date`.

4. **Validation, CSV/Batch Ingestion, Offline Providers & API:**
   - Extended [validators.py](file:///d:/Projects/StockPile/backend/app/data/validation/validators.py), [csv_loader.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/csv_loader.py), [batches.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/batches.py), and offline [base.py](file:///d:/Projects/StockPile/backend/app/data/providers/base.py), [synthetic.py](file:///d:/Projects/StockPile/backend/app/data/providers/synthetic.py), [local_csv.py](file:///d:/Projects/StockPile/backend/app/data/providers/local_csv.py) with corporate-action, market-cap, and fundamental-revision support (`analysis_allow_provider_fallback = False`).
   - Added authenticated paginated `GET /api/v1/data/corporate-actions/{symbol}` alongside extended `GET /api/v1/data/batches` in [data.py](file:///d:/Projects/StockPile/backend/app/api/data.py) and [schemas.py](file:///d:/Projects/StockPile/backend/app/api/schemas.py) (`get_current_user`, `422` validation, `404` missing instrument, masked `500` DB errors).

---

## 3. Exact Modified & Created Files (`20` Files)

| File | Action | Purpose |
| :--- | :--- | :--- |
| [instrument.py](file:///d:/Projects/StockPile/backend/app/database/models/instrument.py) | Modified | Added `corporate_actions` and `market_cap_history` ORM relationships |
| [market_data.py](file:///d:/Projects/StockPile/backend/app/database/models/market_data.py) | Modified | Added `CorporateActionType`, `CorporateAction`, and `MarketCapHistory` ORM models + `CHECK`s |
| [fundamental.py](file:///d:/Projects/StockPile/backend/app/database/models/fundamental.py) | Modified | Evolved `Fundamental` revision lineage, `NULLS NOT DISTINCT` unique index, and `CHECK` constraints |
| [models/\_\_init\_\_.py](file:///d:/Projects/StockPile/backend/app/database/models/__init__.py) | Modified | Exported `CorporateAction`, `CorporateActionType`, `MarketCapHistory`, `QuarterlyResult` |
| [58e28da1e0db_stage12_corporate_actions_and_.py](file:///d:/Projects/StockPile/backend/migrations/versions/58e28da1e0db_stage12_corporate_actions_and_.py) | Created | Reversible Alembic migration revising `4adebb6a26ed` (`stockpile_test_db` ONLY) |
| [normalization/\_\_init\_\_.py](file:///d:/Projects/StockPile/backend/app/data/normalization/__init__.py) | Modified | Exported corporate-action validation, dividend payout, and backward adjustment APIs |
| [corporate_actions.py](file:///d:/Projects/StockPile/backend/app/data/normalization/corporate_actions.py) | Created | Corporate action validation, bonus term conversion, cash-dividend credits, DB ingestion |
| [adjuster.py](file:///d:/Projects/StockPile/backend/app/data/normalization/adjuster.py) | Created | Causal backward price/volume OHLCV adjuster (`split_bonus_only` / `total_return`) |
| [market_cap.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/market_cap.py) | Created | Decimal INR market-cap computation, PIT history snapshots without forward share backfill |
| [fundamental_loader.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/fundamental_loader.py) | Created | Revision-preserving fundamental ingestion and 15:30 IST PIT selection |
| [csv_loader.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/csv_loader.py) | Modified | Added strict CSV parsers for corporate actions, market cap, and fundamentals |
| [batches.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/batches.py) | Modified | Added deterministic SHA-256 batch coordinators for Stage 1.2 datasets |
| [validators.py](file:///d:/Projects/StockPile/backend/app/data/validation/validators.py) | Modified | Hardened `FundamentalValidator` (finite bounds, IST `published_at` cutoff, `0` vs `None`) |
| [base.py](file:///d:/Projects/StockPile/backend/app/data/providers/base.py) | Modified | Extended offline research provider contracts with PIT fundamentals/market-cap methods |
| [synthetic.py](file:///d:/Projects/StockPile/backend/app/data/providers/synthetic.py) | Modified | Added offline deterministic corporate-action, market-cap, and revision fixtures |
| [local_csv.py](file:///d:/Projects/StockPile/backend/app/data/providers/local_csv.py) | Modified | Added offline local CSV parsing for corporate actions, market cap, and fundamentals |
| [analysis_service.py](file:///d:/Projects/StockPile/backend/app/services/analysis_service.py) | Modified | Integrated PIT fundamental revision selection and warning surfacing |
| [schemas.py](file:///d:/Projects/StockPile/backend/app/api/schemas.py) | Modified | Added `CorporateActionResponse` / `CorporateActionListResponse` schemas |
| [data.py](file:///d:/Projects/StockPile/backend/app/api/data.py) | Modified | Added authenticated paginated `GET /api/v1/data/corporate-actions/{symbol}` |
| [test_stage12_corporate_actions_and_fundamentals.py](file:///d:/Projects/StockPile/tests/test_stage12_corporate_actions_and_fundamentals.py) | Created | `11` unit, DB, migration/schema, and API tests for Stage 1.2 invariants |

---

## 4. Verification Results & Database State

| Verification Check | Scope | Exit | Exact Observed Result |
| :--- | :--- | :---: | :--- |
| `.\.venv\Scripts\python.exe -m compileall -q backend ml tests` | Full Python tree | `0` | Clean bytecode compilation (`0` errors) |
| `.\.venv\Scripts\ruff.exe check <20 Stage 1.2 files>` | All Stage 1.2 files | `0` | `All checks passed!` (`65` pre-existing Phase 0 lint items remain isolated in untouched files) |
| `.\.venv\Scripts\mypy.exe --explicit-package-bases backend/app` | Full `backend/app` (`80` files) | `0` | `Success: no issues found in 80 source files` |
| `.\.venv\Scripts\mypy.exe --explicit-package-bases <18 Stage 1.2 modules>` | Non-migration/non-test Stage 1.2 | `0` | `Success: no issues found in 18 source files` |
| `.\.venv\Scripts\python.exe -m pytest tests/ -q` | Full test suite (`12` test modules) | `0` | **`170 passed in 29.70s`** (`0` failed, `0` skipped; `159` prior + `11` Stage 1.2 tests) |
| `alembic current` & `alembic check` (`stockpile_test_db`) | `stockpile_test_db` | `0` | `58e28da1e0db (head)`; `No new upgrade operations detected.` (round-trip `58e28da1e0db -> 4adebb6a26ed -> 58e28da1e0db` verified earlier) |
| `alembic current` & DB zero-leak check (`stockpile_db` & `stockpile_test_db`) | PostgreSQL isolation | `0` | `stockpile_db` at `4adebb6a26ed` (`27` tables, `26` domain tables, `0` rows); `stockpile_test_db` at `58e28da1e0db` (`29` tables, `28` domain tables, `0` leaked rows); `stockpile` (`0` tables) & `munchly` untouched |

---

## 5. Independent QA Verdict & Remaining Observations

- **QA Verdict (`qa-security-engineer`):** **`APPROVED`** (`0` `CRITICAL`, `0` `HIGH`, `0` `MEDIUM` blockers; verified runtime config `trading_mode=PAPER`, `initial_capital=5000.0`, `leverage_enabled=False`, `short_selling_enabled=False`, `analysis_allow_provider_fallback=False`, `is_external_provider_permitted=False`).
- **Remaining `LOW` Observations (Resolved in Stage 1.2.1):**
  All three Stage 1.2 `LOW` items above were resolved and independently re-verified in [PHASE1_STAGE_1_2_1_REPORT.md](file:///d:/Projects/StockPile/docs/PHASE1_STAGE_1_2_1_REPORT.md) (`173 passed in 15.64s`, QA `APPROVED`):
  1. `adjust_ohlcv_as_of` ([adjuster.py](file:///d:/Projects/StockPile/backend/app/data/normalization/adjuster.py#L165-L254)) now rejects duplicate/conflicting `(action_type, ex_date)` rows and mixed/inconsistent `instrument_id`/`isin`/`symbol`/`exchange` inputs up front before factor calculation.
  2. `ingest_corporate_actions` ([corporate_actions.py](file:///d:/Projects/StockPile/backend/app/data/normalization/corporate_actions.py#L394-L506)) and `ingest_market_cap_history` ([market_cap.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/market_cap.py#L195-L210)) now compare `is_synthetic`, `is_official_feed`, and `provenance_tier` via `assert_matching_provenance` and raise explicit provenance conflicts on mismatch.
  3. `AnalysisService._load_db_quant_universe_with_warnings` ([analysis_service.py](file:///d:/Projects/StockPile/backend/app/services/analysis_service.py#L406-L550)) now aggregates and propagates `NON_PIT_LEGACY_ROW`, `SYNTHETIC_FUNDAMENTAL_DATA`, and legacy-exclusion warnings cleanly through `bundle.warnings` and persisted `StockAnalysis.evidence["warnings"]`.
- **Remaining `INFO` Notes & Deferred Items:**
  - `parse_fundamentals_csv` and `FundamentalValidator` defer strict temporal/range rejections cleanly to `ingest_fundamentals` and PostgreSQL `CHECK` constraints.
  - Docker CLI/daemon remains unavailable on this Windows host (container build/boot remains unverified).

---

## 6. Research-Quality, Provenance & Scope Disclosure

> [!IMPORTANT]
> **Mathematical Calculation Correctness vs. Upstream Source-Data Correctness:**  
> Stage 1.2 establishes deterministic **calculation and temporal cutoff integrity** ($F_t(\tau)$, inverse volume scaling, decimal market-cap arithmetic, 15:30 IST point-in-time cutoffs, and non-overwriting revisions). It does **not** guarantee the completeness or accuracy of external corporate action histories, third-party CSVs, or unverified/legacy filings where `published_at IS NULL`. **All Stage 1.2 synthetic providers and fixtures (`is_synthetic=True`) exist solely to validate invariant math and database lineage and must NOT be interpreted as real historical market performance or investment evidence.**

- **Post-Stage 1.2 Status (Stage 1.2.1 Follow-Up Complete):**
  1. Stage 1.2 migration `58e28da1e0db` has been authorized and applied cleanly to `stockpile_db` post-backup (`stockpile_db_4adebb6a26ed.dump`), and all three Stage 1.2 `LOW` hardening items are verified in [PHASE1_STAGE_1_2_1_REPORT.md](file:///d:/Projects/StockPile/docs/PHASE1_STAGE_1_2_1_REPORT.md).
  2. Awaiting explicit authorization to proceed to **Phase 1 Stage 1.3** (Chronological Next-Open Backtesting Engine).
