# Phase 1 Stage 1.2.1 Report — `stockpile_db` Stage 1.2 Migration & Defensive Hardening

**Date:** 2026-11-30  
**Target Migration (`stockpile_db`):** `4adebb6a26ed -> 58e28da1e0db (head)` *(authorized, backed up prior to upgrade, zero rows affected)*  
**Test DB (`stockpile_test_db`):** `58e28da1e0db (head)` *(clean schema & `alembic check`)*  
**Independent QA Verdict:** **`APPROVED`** (`qa-security-engineer`, `0` `CRITICAL` / `HIGH` / `MEDIUM` findings; `2` minor `LOW` observations & `3` `INFO` notes documented below)

---

## 1. Authorized `stockpile_db` Migration Verification (`4adebb6a26ed -> 58e28da1e0db`)

Stage 1.2 Alembic revision `58e28da1e0db` was applied cleanly to `stockpile_db` under all required safeguards (no reset, truncation, recreation, or downgrade):
- **Target Identity Confirmed Pre-Upgrade:** `host=localhost`, `port=5432`, `db=stockpile_db`, `role=stockpile`, starting `alembic current = 4adebb6a26ed`.
- **Fresh Recoverable Backup Taken & Verified:** `C:\Users\lenovo\.gemini\antigravity\brain\6df8a704-a826-4242-8fac-9193394316ca\scratch\stockpile_db_4adebb6a26ed.dump` (`92,360` bytes, `PGDMP` custom archive header, `241` TOC entries verified via `pg_restore.exe --list`).
- **Migration Execution (`alembic upgrade head`):** Upgraded `4adebb6a26ed -> 58e28da1e0db (stage12_corporate_actions_and_fundamentals)`.
- **Post-Migration Verification:**
  - `alembic current`: `58e28da1e0db (head)` (`exit 0`); `alembic check`: `No new upgrade operations detected.` (`exit 0`).
  - Schema parity: `29` total tables (`28` domain tables + `alembic_version`), `9` PostgreSQL enum types (including `corporate_action_type_enum`), `ix_fundamentals_instrument_period_rev` (`NULLS NOT DISTINCT`), `uq_corporate_actions_identity`, `uq_market_cap_history_instrument_date`, and all Stage 1.2 `CHECK` constraints (`12` named / `22` `information_schema` CHECKs on `corporate_actions`, `12` / `20` on `fundamentals`, `5` / `16` on `market_cap_history`).
  - Data integrity: `0` rows across all domain tables (`nonzero={}`), matching prior empty state.
  - Database isolation: `stockpile_test_db` remains at `58e28da1e0db (head)` (`29` tables, `0` leaked rows); `stockpile` (`8,279,743` bytes, `0` public tables, `alembic=None`) and `munchly` (`10,147,519` bytes, `0` backends, `0/0/0` writes) remain untouched.

---

## 2. Stage 1.2.1 Defensive-Hardening Changes (`5` Files)

All three `LOW` observations from [PHASE1_STAGE_1_2_REPORT.md](file:///d:/Projects/StockPile/docs/PHASE1_STAGE_1_2_REPORT.md) were resolved strictly within the authorized files without altering adjustment mathematics, dividend accounting, revision semantics, 15:30 IST cutoffs, DB schemas, or starting Stage 1.3:

1. **Corporate-Action Adjustment Input Validation ([adjuster.py](file:///d:/Projects/StockPile/backend/app/data/normalization/adjuster.py)):**
   - Added `_norm_optional_str`, `_norm_optional_int` (reusing strict `_coerce_decimal_strict` boolean/NaN/Inf rejection), `_extract_single_instrument_identity`, and `_extract_prices_identity`.
   - `_normalize_actions_rows` now executes up front inside `adjust_ohlcv_as_of` (before `work.empty` early return or factor computation), rejects mixed or inconsistent `instrument_id`/`isin`/`symbol`/`exchange` values across `actions_df` (and mismatches against `prices_df`), validates all records through `validate_corporate_actions`, and fails closed on duplicate or conflicting `(action_type, ex_date)` rows while preserving raw-series callers and case/whitespace-normalized single-symbol inputs.

2. **Provenance Consistency on Idempotent Ingestion ([corporate_actions.py](file:///d:/Projects/StockPile/backend/app/data/normalization/corporate_actions.py), [market_cap.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/market_cap.py)):**
   - Added shared `assert_matching_provenance` helper in [corporate_actions.py](file:///d:/Projects/StockPile/backend/app/data/normalization/corporate_actions.py) comparing `is_synthetic`, `is_official_feed`, and `provenance_tier`, and updated `_same_action_payload` / `_same_action_fields`.
   - Updated both `ingest_corporate_actions` and `ingest_market_cap_history` (reusing `assert_matching_provenance`) so identical numeric/date payloads with conflicting provenance (`synthetic` vs `local_unverified`, `synthetic` vs `official_feed`, or `local_unverified` vs `official_feed`) raise `ValueError("Provenance conflict ...")` rather than silently skipping, while matching data + provenance still skips idempotently.

3. **Point-in-Time Quant-Universe Warning Propagation ([analysis_service.py](file:///d:/Projects/StockPile/backend/app/services/analysis_service.py)):**
   - Added `_load_db_quant_universe_with_warnings` and kept `_load_db_quant_universe` as a thin `pd.DataFrame` wrapper.
   - `_load_db_quant_universe_with_warnings` aggregates `NON_PIT_LEGACY_ROW`, `SYNTHETIC_FUNDAMENTAL_DATA`, `NULL published_at` exclusion notices, and any other PIT warnings across peers in both `reference_date is not None` (`select_point_in_time_fundamentals`) and `reference_date is None` paths.
   - `_load_data_context` propagates aggregated `quant_warnings` into `extra_warnings -> context_warnings -> AnalysisBundle.warnings -> StockAnalysis.evidence["warnings"]` without altering quantitative scoring calculations and while keeping strict default exclusions (`include_synthetic=False, allow_legacy_without_published_at=False`) intact on `select_point_in_time_fundamentals`.

4. **Regression Tests ([test_stage12_corporate_actions_and_fundamentals.py](file:///d:/Projects/StockPile/tests/test_stage12_corporate_actions_and_fundamentals.py)):**
   - Added `TestStage121DefensiveHardening` (`3` test methods: `test_adjuster_rejects_duplicates_conflicts_mixed_symbols_and_accepts_single_symbol`, `test_provenance_conflict_and_matching_reingestion`, and `test_quant_universe_pit_warning_propagation_and_default_exclusion`).

- **`docs/DECISIONS.md` Review:** Reviewed `ADR-016`; no durable architectural decision changed cleanly, so `DECISIONS.md` was left unchanged.

---

## 3. Exact Verification Results

| Check | Scope | Exit | Exact Result |
| :--- | :--- | :---: | :--- |
| `.\.venv\Scripts\python.exe -m pytest tests/test_stage12_corporate_actions_and_fundamentals.py -v` | Stage 1.2 + 1.2.1 tests | `0` | **`14 passed in 3.18s`** |
| `.\.venv\Scripts\python.exe -m pytest tests/ -q` | Full backend test suite (`12` modules) | `0` | **`173 passed in 15.64s`** *(QA re-run: `173 passed in 15.44s`; `0` failed, `0` skipped)* |
| `.\.venv\Scripts\ruff.exe check <5 Stage 1.2.1 changed files>` | Changed modules & tests | `0` | **`All checks passed!`** |
| `.\.venv\Scripts\mypy.exe --explicit-package-bases <4 changed backend modules>` | Changed backend Python | `0` | **`Success: no issues found in 4 source files`** |
| `.\.venv\Scripts\mypy.exe --explicit-package-bases backend/app` | Full `backend/app` (`80` files, QA run) | `0` | **`Success: no issues found in 80 source files`** |
| `.\.venv\Scripts\python.exe -m compileall -q backend ml tests` | Full Python tree | `0` | Clean bytecode compilation |
| `alembic current` & `alembic check` (`stockpile_db` & `stockpile_test_db`) | Schema parity & drift check | `0` | Both DBs at `58e28da1e0db (head)`, `No new upgrade operations detected.`, `0` rows |

---

## 4. Independent QA Verdict & Remaining Limitations

- **Independent QA (`qa-security-engineer`):** **`APPROVED`** (`0` `CRITICAL` / `HIGH` / `MEDIUM` blockers; verified `trading_mode=PAPER`, `initial_capital=5000.0`, `analysis_allow_provider_fallback=False`, `is_external_provider_permitted=False`, `leverage_enabled=False`, `short_selling_enabled=False`, and `backend/app/backtesting/` still placeholder-only).
- **Remaining `LOW` Observations (Post-Stage 1.2.1):**
  1. `adjuster.py` (`_df_cell_clean` / `_norm_optional_str`) checks `isinstance(val, float) and pd.isna(val)` rather than non-float `pd.NA` in pandas nullable `StringDtype`/`Int64` extension dtypes (`pd.NA` would coerce to `"<NA>"`; standard object/`float64` DataFrames behave cleanly).
  2. `analysis_service.py` (`_load_db_quant_universe_with_warnings`) forwards `excluded_legacy_peers` warnings on the `< 2` instruments early return, while omitting non-standard `other_warnings` if no quant universe is formed.
- **Remaining `INFO` Notes & Limitations:**
  - `.env` / `config.py` keep `yfinance_enabled=True` while `analysis_allow_provider_fallback=False` (`is_external_provider_permitted=False`); internal callers explicitly passing `allow_provider_fallback=True` under development mode are still gated by config.
  - `backend/app/backtesting/__init__.py` and `backend/app/api/endpoints.py:550-571` (`/backtests/` stub) are pre-existing Phase 0 placeholders, not Stage 1.3 code; pre-existing toolchain notes (`2` `mypy` `annotation-unchecked` notes in `registry.py`, `pytest-asyncio` fixture loop-scope deprecation warning, and `65` repo-wide untouched Phase 0 `ruff` items) remain.
  - Docker CLI/daemon remains unavailable on this Windows host (container build/boot unverified), and upstream market/corporate-action source-feed completeness remains external to calculation guarantees.

---

## 5. Stop State

Stage 1.2.1 is complete and verified across both PostgreSQL databases (`stockpile_db` and `stockpile_test_db` at `58e28da1e0db`). Implementation has stopped cleanly awaiting explicit authorization to proceed to **Phase 1 Stage 1.3**.
