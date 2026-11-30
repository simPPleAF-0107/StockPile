# Phase 1 Stage 1.3 — Workstream 4 Report (Persistence & API Integration)

**Status:** COMPLETE (`qa-security-engineer`: **GO / APPROVED**)  
**Stage & Workstream:** Phase 1 Stage 1.3, Workstream 4 — Persistence & API Integration  
**Alembic Test DB Revision:** `33c8a72e4933` (`stockpile_test_db` ONLY, upgraded post-backup)  
**Main Database (`stockpile_db`):** Pre-authorization closure held at `58e28da1e0db`; **subsequently authorized & migrated (`2026-11-30`) to `33c8a72e4933 (head)`** post-backup (`29` domain tables, `10` enum types, `0` rows — see Section 6)  
**Operating Mode Invariant:** `PAPER` (`INR 5,000` default initial capital; no live execution, derivatives, or leverage)

---

## 1. Exact Files Created & Modified

### Created
1. `backend/migrations/versions/33c8a72e4933_stage13_backtest_persistence.py` — Alembic migration upgrading `58e28da1e0db` -> `33c8a72e4933` (`backtest_status_enum`, `backtest_runs` ownership/reproducibility/metrics/audit columns & constraints, `backtest_trades` FIFO lot/fee attribution & `Numeric(16, 6)` precision, and `backtest_equity_points` daily cash/positions/NAV table) with full reversible `downgrade()`.
2. `backend/app/services/backtest_service.py` — Transactional orchestration & ownership-enforced persistence service (`BacktestService`), configuration conversion (`to_backtest_config`), canonical hashing (`compute_request_hash`, `compute_reproducibility_hash`), DB replay helper (`reconstruct_backtest_config`), and typed exception hierarchy (`BacktestValidationError`, `BacktestConflictError`, `BacktestModeError`, `BacktestNotFoundError`, `BacktestPersistenceError`).
3. `backend/app/api/backtests.py` — Authenticated, ownership-scoped FastAPI router under `/api/v1/backtests` replacing Stage 0.x placeholder stubs.
4. `tests/test_stage13_backtest_api.py` — 5 end-to-end persistence, schema/constraint, security/IDOR, Decimal precision, idempotency, failure-path, DB rollback, and replay tests.

### Modified
1. `backend/app/backtesting/types.py` — Added backward-compatible `positions: tuple[dict[str, Any], ...] = ()` snapshot field to `EquityPointRecord`.
2. `backend/app/backtesting/execution.py` — Resolved QA Workstream 3 `[INFO]` item: updated `OPEN_AT_END` `entry_quantity` display to `max(1, int(lot.orig_entry_quantity_remaining.to_integral_value(rounding=ROUND_HALF_UP)))` so partially closed or reverse-split lots report surviving original share counts cleanly.
3. `backend/app/backtesting/engine.py` — Populated daily close `positions` snapshots (`instrument_id`, `symbol`, `quantity`, `cost_basis`, `mark_price`, `market_value`) on `EquityPointRecord` from `ledger.mark_to_market_invested(...)` without modifying financial math.
4. `backend/app/database/models/backtest.py` — Replaced placeholder `BacktestRun` / `BacktestTrade` with complete Decimal-typed `BacktestStatus`, `BacktestRun`, `BacktestTrade`, and `BacktestEquityPoint` ORM models, constraints, and indexes.
5. `backend/app/database/models/user.py` & `backend/app/database/models/__init__.py` — Added `User.backtest_runs` (`lazy="noload"`, `cascade="all, delete-orphan"`) and exported `BacktestStatus`, `BacktestEquityPoint`.
6. `backend/app/api/schemas.py` — Replaced placeholder `BacktestCreate` / `BacktestResponse` with strict Workstream 4 request/response contracts (`BacktestUniverseCreate`, `BacktestCostConfigCreate`, `BacktestSlippageConfigCreate`, `BacktestRiskParamsCreate`, `BacktestCreate`, `BacktestResponse`, `BacktestSummaryResponse`, `BacktestListResponse`, `BacktestTradeResponse`, `BacktestTradeListResponse`, `BacktestEquityPointResponse`, `BacktestEquityCurveListResponse`, `BacktestStatusResponse`, `BacktestDeleteResponse`).
7. `backend/app/services/__init__.py` — Exported `BacktestService`, exceptions, and `reconstruct_backtest_config`.
8. `backend/app/api/endpoints.py` & `backend/app/main.py` — Removed stub `backtest_router` from `endpoints.py` and wired persistent `backend.app.api.backtests.router` in `main.py`.

---

## 2. Schema & Migration Design (`33c8a72e4933`)

- **Enum Type:** `backtest_status_enum` (`PENDING`, `RUNNING`, `COMPLETED`, `FAILED`, `CANCELLED`), created explicitly with `checkfirst=True` in `upgrade()` and dropped explicitly in `downgrade()`.
- **`backtest_runs`:**
  - **Ownership & Security:** Non-null `user_id` (`UUID`, `FK -> users.id ON DELETE CASCADE`), `ix_backtest_runs_user_created`, `ix_backtest_runs_user_status`, partial unique `uq_backtest_runs_user_idempotency_key` (`WHERE idempotency_key IS NOT NULL`).
  - **Strategy, Window & Capital:** `strategy_name`, `strategy_params` (`JSONB`), `universe_spec` (`JSONB`), `benchmark_name`, full reconstructed `config` (`JSONB`), `start_date`, `end_date`, `initial_capital` (`Numeric(20, 2)`), `final_value` (`Numeric(20, 2)`, nullable).
  - **Methodology & Reproducibility:** `methodology_version`, `ca_methodology_version`, `cost_model_version`, `slippage_model_version`, `cost_config` (`JSONB`), `slippage_config` (`JSONB`), `settlement_lag_days`, `enforce_risk_gates`, `unconstrained_research`, `risk_config` (`JSONB`), `execution_assumptions` (`JSONB`), `reproducibility_hash` (`String(64)`, indexed `ix_backtest_runs_repro_hash`).
  - **Provenance & Validation:** `provenance_tier` (`synthetic | local_unverified | official_feed`), `is_official_feed`, `is_synthetic`, `dataset_provenance` (`JSONB`), `data_batch_ids` (`JSONB`), `validation_report` (`JSONB`), `warnings` (`JSONB`), `error_message` (`String(1024)`), `failure_details` (`JSONB`), `order_events`, `corporate_action_logs`, `dividend_events`.
  - **Nullable Metrics & Charges:** `total_return`, `cagr`, `volatility`, `sharpe_ratio`, `sortino_ratio`, `max_drawdown`, `current_drawdown`, `calmar_ratio`, `var_95`, `var_99`, `cvar_95`, `beta_vs_nifty`, `benchmark_return`, `benchmark_cagr`, `active_cagr_spread`, `alpha`, `win_rate`, `profit_factor`, `total_trades`, `open_positions_count`, `turnover`, `cumulative_turnover`, `exposure_pct`, `avg_cash_pct` (`Float`/`Integer` nullable), `total_charges`/`total_slippage` (`Numeric(16, 6)` nullable), `total_dividends` (`Numeric(20, 2)` nullable), `metrics` (`JSONB` nullable), and timestamps (`created_at`, `started_at`, `completed_at`, `updated_at`).
  - **CHECK Constraints (`8`):** `ck_backtest_runs_date_order`, `ck_backtest_runs_initial_capital_pos`, `ck_backtest_runs_final_value_nonneg`, `ck_backtest_runs_settlement_nonneg`, `ck_backtest_runs_provenance_tier`, `ck_backtest_runs_no_synthetic_official`, `ck_backtest_runs_tier_flags_consistent`, and `ck_backtest_runs_failed_no_final_value` (`status <> 'FAILED' OR final_value IS NULL`).
- **`backtest_trades`:**
  - Altered `charges` from `Numeric(12, 4)` nullable to `Numeric(16, 6)` `NOT NULL` matching `FEE_QUANT`; added `lot_sequence` (`UQ(backtest_id, lot_sequence)`), `symbol`, `signal_date`, `raw_entry_price` (`Numeric(16, 4)`), `entry_quantity`, `split_factor` (`Numeric(16, 8)`), `remaining_cost_basis` (`Numeric(20, 2)`), 8 granular charge columns (`Numeric(16, 6)`), `holding_days`, `exit_reason`, `signal_score`, plus `ix_backtest_trades_instrument_entry`.
  - **CHECK Constraints (`9`):** Side check, `signal_date <= entry_date`, `exit_date >= entry_date`, positive prices/quantities/split factor, valid `exit_reason`, and `ck_backtest_trades_open_vs_closed_nulls` enforcing `exit_date`, `exit_price`, `pnl`, `holding_days` are strictly `NULL` on `OPEN_AT_END` and non-null otherwise.
- **`backtest_equity_points`:**
  - `backtest_id` (`UUID FK -> backtest_runs.id ON DELETE CASCADE`), `trading_date` (`UQ(backtest_id, trading_date)` + `ix_backtest_equity_points_run_date`), `portfolio_value`, `cash_balance`, `settled_cash`, `unsettled_cash`, `dividend_receivable`, `invested_value`, `turnover_inr`, `dividends_inr` (`Numeric(20, 2)`), `benchmark_value` (`Numeric(18, 4)` nullable), `charges_inr`/`slippage_inr` (`Numeric(16, 6)`), `drawdown`, `daily_return` (nullable), `gross_exposure_pct`, and `positions` (`JSONB`).
  - **CHECK Constraints (`3`):** Non-negative balances (`portfolio_value`, `cash_balance`, `settled_cash`, `unsettled_cash`, `dividend_receivable`, `invested_value`), non-negative flows (`turnover_inr`, `charges_inr`, `slippage_inr`, `dividends_inr`), and `benchmark_value IS NULL OR benchmark_value > 0`.

---

## 3. API Contracts (`/api/v1/backtests`)

All endpoints require `Authorization: Bearer <access_token>` (`get_current_user`) and preserve exact `Decimal` strings in JSON serialization and explicit `None` nullability on missing/failed values:

| Method & Path | Response Schema | Purpose & Filters |
| :--- | :--- | :--- |
| `POST /api/v1/backtests/` (`201`) | `BacktestResponse` | Validates request (`422`), enforces `PAPER` mode (`403`) & user-scoped `Idempotency-Key` (`409` conflict / replay flag), runs Stage 1.3 `BacktestEngine` via `asyncio.to_thread` on DB-only data, persists `COMPLETED` (with FIFO trades & equity curve) or `FAILED` (`final_value=None`, empty metrics), and writes `AuditLog`. |
| `GET /api/v1/backtests/` (`200`) | `BacktestListResponse` | Paginated (`limit` 1–200, `offset >= 0`) user-owned list filtered by optional `strategy_name`, `status`, `is_synthetic`. |
| `GET /api/v1/backtests/{backtest_id}` (`200`) | `BacktestResponse` | Retrieves owned run details, metrics, versions, provenance, batch IDs, assumptions, validation report, warnings, and counts (`404` otherwise). |
| `GET /api/v1/backtests/{backtest_id}/trades` (`200`) | `BacktestTradeListResponse` | Paginated (`limit` 1–500, `offset >= 0`) FIFO lots ordered by `lot_sequence`, filterable by `symbol` and `exit_reason`. |
| `GET /api/v1/backtests/{backtest_id}/equity-curve` (`200`) | `BacktestEquityCurveListResponse` | Paginated (`limit` 1–2000, `offset >= 0`) daily curve ordered by `trading_date`, filterable by `start_date`/`end_date` (`422` if `start_date > end_date`). |
| `GET /api/v1/backtests/{backtest_id}/status` (`200`) | `BacktestStatusResponse` | Execution status, `is_complete`, timestamps, failure details, validation report, warnings, reproducibility/batch metadata, `order_events`, `corporate_action_logs`, and `dividend_events`. |
| `DELETE /api/v1/backtests/{backtest_id}` (`200`) | `BacktestDeleteResponse` | Deletes owned run (cascade-removing `backtest_trades` & `backtest_equity_points`) and logs `BACKTEST_DELETED` to `AuditLog`. |

---

## 4. Ownership, Security & Validation Controls

- **Query-Boundary IDOR Protection:** Every lookup (`_get_owned_run_or_404`) and list query executes `WHERE BacktestRun.id == backtest_id AND BacktestRun.user_id == user_id` directly at the PostgreSQL layer, uniformly returning HTTP `404` (`"Backtest run not found"`) on missing or cross-user IDs so no ID existence oracle is exposed.
- **User-Scoped Idempotency:** Optional `Idempotency-Key` uniqueness is scoped to `(user_id, idempotency_key)` and compares canonical `request_hash` values (`409 Conflict` on mismatched payload).
- **Strict Pydantic & Domain Validation (`422`):** Rejects unknown schema fields (`extra="forbid"`), unapproved `strategy_name`s, unknown strategy parameter keys, booleans/floats for integer counts, non-finite numbers, invalid date ordering (`start_date >= end_date`), out-of-range `initial_capital` or monetary fees (`> 1,000,000`), invalid universe definitions, malformed cost schedules, and out-of-range `risk_params` (`[0, 100]` percentage points aligned 1:1 with `RiskEngine`).
- **Transaction Safety & Paper Lock:** `settings.trading_mode.value == "PAPER"` enforced explicitly; `AsyncSession` transactions use nested savepoints for duplicate-key races and roll back cleanly on mid-flight DB errors without leaking `RUNNING` rows.

---

## 5. Test-Database Migration Evidence & Verification Outputs

### Backup & Test-DB Migration (`stockpile_test_db` ONLY)
1. **Pre-Migration Backup:** `pg_dump -F c` captured clean `stockpile_test_db` dump prior to migration at `C:\Users\lenovo\.gemini\antigravity\brain\9cc994ee-1985-4063-a740-7b5783598095\scratch\stockpile_test_db_58e28da1e0db.dump` (`106,868` bytes).
2. **Migration Upgrade -> Check -> Downgrade -> Upgrade -> Check (`ALEMBIC_DATABASE_URL -> stockpile_test_db`):**
   - `alembic upgrade head` -> `58e28da1e0db -> 33c8a72e4933` (clean)
   - `alembic current` -> `33c8a72e4933 (head)`
   - `alembic check` -> `No new upgrade operations detected.`
   - `alembic downgrade 58e28da1e0db` -> `33c8a72e4933 -> 58e28da1e0db` (dropped `backtest_equity_points`, new columns/constraints/indexes, altered `charges` back to `Numeric(12, 4)`, dropped `backtest_status_enum`)
   - `alembic upgrade head` -> re-applied cleanly to `33c8a72e4933 (head)`
   - `alembic check` -> `No new upgrade operations detected.`
3. **Final Database State Verification:**
   - **`stockpile_test_db`:** `alembic=[('33c8a72e4933',)]`, `domain_tables=29` (`30` total tables including `alembic_version`), `enums=10`, `non_empty=[]` (**0 leaked rows**), `alembic check` -> `No new upgrade operations detected.`
   - **Main database `stockpile_db` confirmation:** **NOT MIGRATED** — verified at `alembic=[('58e28da1e0db',)]`, `domain_tables=28` (`29` total tables), `enums=9`, `non_empty=[]` (**0 leaked rows**). Original `stockpile` and `munchly` databases untouched.

### Post-Final-Edit Test & Static Check Results
- `.\.venv\Scripts\python.exe -m pytest tests\test_stage13_backtest_api.py tests\test_stage13_backtesting.py -v` -> **`39 passed in 7.84s`** (QA re-run: `39 passed in 8.17s`)
- `.\.venv\Scripts\python.exe -m pytest tests\ -q` -> **`212 passed in 21.48s`** (QA re-run: `212 passed in 22.66s`)
- `.\.venv\Scripts\ruff.exe check <all Workstream 3 & 4 files>` -> **`All checks passed!`** (exit `0`)
- `.\.venv\Scripts\mypy.exe --explicit-package-bases backend\app` -> **`Success: no issues found in 89 source files`** (exit `0`)
- `.\.venv\Scripts\python.exe -m compileall -q backend ml tests` -> exit **`0`**

### Independent `qa-security-engineer` Audit Summary
- **Initial Audit Verdict:** `NO-GO (CHANGES_REQUIRED)` with `1 HIGH` (`BacktestRiskParamsCreate` `[0, 1]` vs `RiskEngine` `[0, 100]` 100x scaling mismatch), `2 LOW` (`sortino_ratio` omitted from `_serialize_run_summary`; missing upper bound on `BacktestCostConfigCreate` INR fees), and `1 INFO` (`asyncio.to_thread` suggestion + unbounded `all_eligible` universe size).
- **Remediation & Final Verdict:** **`GO (APPROVED)`** — resolved the `[HIGH]` risk parameter percentage-point alignment, populated `sortino_ratio` in list summaries, added `le=Decimal("1000000")` monetary fee caps, offloaded `BacktestEngine().run` to `asyncio.to_thread`, and expanded `tests/test_stage13_backtest_api.py` coverage. Zero unresolved blocking findings.

---

## 6. Known Limitations & Remaining Scope

1. **Universe Size Guard (`all_eligible` / `index_constituents`):** While `explicit_instruments` limits `instrument_ids` to `<= 500`, `all_eligible` and `index_constituents` rely on database universe filtering without an explicit upper instrument count cutoff yet (QA `[INFO]` note).
2. **Synchronous Request-Response HTTP Lifecycle:** `POST /api/v1/backtests/` runs simulation inside `asyncio.to_thread` within the HTTP request lifecycle; multi-year full-NSE backtests should use an asynchronous background job queue when scaling beyond research volumes.
### Database & Stage Closure Status (Updated Post-Authorization)
- **Canonical `stockpile_db`:** Following independent migration safety review (`GO`) and explicit user authorization (`2026-11-30`), backed up (`stockpile_db_58e28da1e0db.dump`, `106,827` bytes, `PGDMP`, `264` TOC entries via `pg_restore -l`) and upgraded from `58e28da1e0db` -> `33c8a72e4933 (head)` (`29` domain tables, `10` enums, `alembic check` clean, `0` rows; full `212/212` pytest suite passing post-upgrade).
- **Remaining Stage 1.3 Workstreams (Not Yet Authorized):**
  - Workstream 5 (full end-to-end integration verification) and Workstream 6 (`docs/PHASE1_STAGE_1_3_REPORT.md` plus `TODO.md` and `DECISIONS.md` closure).
