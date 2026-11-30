# Phase 1 Stage 1.3 — Final Migration Safety Review (`33c8a72e4933`)

**Target Migration:** [33c8a72e4933_stage13_backtest_persistence.py](file:///d:/Projects/StockPile/backend/migrations/versions/33c8a72e4933_stage13_backtest_persistence.py)  
**Revision Chain:** `58e28da1e0db` -> `33c8a72e4933`  
**Review Mode:** Strictly read-only inspection across `stockpile_db` (`58e28da1e0db`), `stockpile_test_db` (`33c8a72e4933`), migration AST, and SQLAlchemy `Base.metadata` (no application edits, no DDL/writes on `stockpile_db`).

---

## Recommendation: **GO** for Migrating `stockpile_db` (Under Pre-Flight Backup & Zero-Row Gate)

Migration `33c8a72e4933` is **safe for the currently verified empty canonical `stockpile_db`** (`28` domain tables, `0` rows across every table, exact predecessor schema at `58e28da1e0db`, and 100% ORM/constraint/index/numeric parity verified against `stockpile_test_db` via `alembic check`).  
No code or migration rewrite is required before migrating the currently empty `stockpile_db`, provided the authorization run performs a fresh `pg_dump` backup first, re-confirms `0` rows in `backtest_runs`/`backtest_trades` immediately prior to `alembic upgrade head`, and runs post-upgrade verification.

*(Note: For any **populated** third-party or future installation containing legacy rows, this migration would fail closed and require an explicit backfill/archival plan—classified as **MEDIUM** for general portability below, **Informational** for empty `stockpile_db`.)*

---

## 1. Predecessor (`58e28da1e0db`) vs. Target (`33c8a72e4933`) & Live Zero-Row Verification

Verified by live read-only PostgreSQL queries (`2026-11-30`):

| Database | Alembic Revision | Domain Tables | Enum Types | Total Non-Empty Tables | `backtest_runs` Rows | `backtest_trades` Rows |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`stockpile_db` (Predecessor)** | `58e28da1e0db` | `28` | `9` | `[]` (**0 rows**) | `0` (`17` cols, `0` FKs, `0` CKs, `1` index) | `0` (`11` cols, `2` FKs, `0` CKs, `1` index) |
| **`stockpile_test_db` (Upgraded)** | `33c8a72e4933 (head)` | `29` | `10` | `[]` (**0 rows**) | `0` (`69` cols, `1` FK, `8` CKs, `5` indexes) | `0` (`29` cols, `2` FKs, `9` CKs, `3` indexes) |

- **`stockpile_db` (`58e28da1e0db` predecessor details):**
  - `backtest_runs` (`17` cols): `id` (`UUID`, PK), `strategy_name` (`VARCHAR(128)`), `config` (`JSONB` nullable), `start_date`, `end_date`, `initial_capital` (`NUMERIC(20, 2)`), `final_value` (`NUMERIC(20, 2)` nullable), `cagr`, `sharpe_ratio`, `sortino_ratio`, `max_drawdown`, `win_rate`, `profit_factor`, `total_trades`, `benchmark_return`, `alpha`, `created_at` (`TIMESTAMPTZ`, `server_default=now()`). Index: `ix_backtest_runs_strategy`. No FKs or `CHECK` constraints.
  - `backtest_trades` (`11` cols): `id` (`BIGINT` PK), `backtest_id` (`UUID` FK `-> backtest_runs.id CASCADE`), `instrument_id` (`BIGINT` FK `-> instruments.id CASCADE`), `side` (`VARCHAR(4)`), `entry_date`, `exit_date` (nullable), `entry_price` (`NUMERIC(16, 4)`), `exit_price` (`NUMERIC(16, 4)` nullable), `quantity` (`INTEGER`), `pnl` (`NUMERIC(20, 2)` nullable), `charges` (`NUMERIC(12, 4)` nullable). Index: `ix_backtest_trades_run`.
  - `backtest_equity_points`: not present (`backtest_status_enum`: not present).
- **`stockpile_test_db` (`alembic check`):** Returned `No new upgrade operations detected.`

---

## 2. Inventory of New `NOT NULL` Columns Without `server_default` & Legacy Failure Risks

Across `upgrade()`, `70` columns are added (`52` on `backtest_runs`, `18` on `backtest_trades`), `1` column is tightened/widened (`backtest_trades.charges`), and `1` new table (`backtest_equity_points`, `18` columns) is created.

### Newly Added `NOT NULL` Columns Without `server_default` (`13` columns) + `alter_column` (`1`)
If legacy rows existed in `backtest_runs` or `backtest_trades`, PostgreSQL would immediately abort `upgrade()` on the very first column below (`NotNullViolation`):

| Table | Column & Migration Line | SQL Type | Legacy Impact on Non-Empty Table |
| :--- | :--- | :--- | :--- |
| `backtest_runs` | `user_id` (L82) | `UUID NOT NULL` | **Fails `NotNullViolation`** unless backfilled to a valid `users.id`. |
| `backtest_runs` | `methodology_version` (L121) | `VARCHAR(64) NOT NULL` | **Fails `NotNullViolation`** without default/backfill. |
| `backtest_runs` | `ca_methodology_version` (L124) | `VARCHAR(64) NOT NULL` | **Fails `NotNullViolation`** without default/backfill. |
| `backtest_runs` | `cost_model_version` (L128) | `VARCHAR(64) NOT NULL` | **Fails `NotNullViolation`** without default/backfill. |
| `backtest_runs` | `slippage_model_version` (L131) | `VARCHAR(64) NOT NULL` | **Fails `NotNullViolation`** without default/backfill. |
| `backtest_runs` | `reproducibility_hash` (L213) | `VARCHAR(64) NOT NULL` | **Fails `NotNullViolation`** without default/backfill. |
| `backtest_trades` | `lot_sequence` (L365) | `INTEGER NOT NULL` | **Fails `NotNullViolation`**, and requires distinct per-run sequence for `uq_backtest_trades_run_seq`. |
| `backtest_trades` | `symbol` (L366) | `VARCHAR(32) NOT NULL` | **Fails `NotNullViolation`** without backfill from `exchange_listings`. |
| `backtest_trades` | `signal_date` (L367) | `DATE NOT NULL` | **Fails `NotNullViolation`**, and must satisfy `signal_date <= entry_date`. |
| `backtest_trades` | `raw_entry_price` (L368) | `NUMERIC(16, 4) NOT NULL` | **Fails `NotNullViolation`** (`> 0` check also applies). |
| `backtest_trades` | `entry_quantity` (L372) | `INTEGER NOT NULL` | **Fails `NotNullViolation`** (`> 0` check also applies). |
| `backtest_trades` | `remaining_cost_basis` (L377) | `NUMERIC(20, 2) NOT NULL` | **Fails `NotNullViolation`**. |
| `backtest_trades` | `exit_reason` (L414) | `VARCHAR(32) NOT NULL` | **Fails `NotNullViolation`**, and must match enum set + `ck_backtest_trades_open_vs_closed_nulls`. |
| `backtest_trades` | `charges` (L416–423, `alter_column`) | `NUMERIC(12,4) NULL` -> `NUMERIC(16,6) NOT NULL` | **Fails `NotNullViolation`** if any legacy row has `charges IS NULL`. |

*(The remaining `57` added columns consist of `29` `NOT NULL` columns with explicit `server_default` clauses—including `backtest_runs.status`, JSONB configs/logs, booleans, `settlement_lag_days`, `provenance_tier`, `updated_at`, `split_factor`, and granular fee breakdown columns—plus `28` explicitly nullable columns for metrics, timestamps, errors, `benchmark_name`, `risk_config`, `idempotency_key`, `holding_days`, and `signal_score`.)*

### Additional Legacy Constraint Failure Points (Even With Defaults)
- `ck_backtest_runs_date_order` (`start_date < end_date`), `ck_backtest_runs_initial_capital_pos` (`initial_capital > 0`), `ck_backtest_runs_final_value_nonneg` (`final_value IS NULL OR final_value >= 0`).
- `ck_backtest_trades_open_vs_closed_nulls`: legacy trades with partially missing `exit_date`, `exit_price`, `pnl`, or `holding_days` would fail check validation.
- `uq_backtest_trades_run_seq`: constant placeholder `lot_sequence` on multi-trade legacy runs would raise `UniqueViolation`.

---

## 3. Foreign Keys, Enums, Indexes, Constraints, Precision & ORM Parity

1. **ORM Metadata Parity (`stockpile_test_db` vs `Base.metadata`):**
   - Verified `0` differences across all `3` tables (`backtest_runs`, `backtest_trades`, `backtest_equity_points`): `col_diff=set()`, `null_diff=[]`, `fk_diff=set()`, `ck_diff=set()`, `uq_diff=set()`, `ix_diff=set()`, zero `Numeric(precision, scale)` discrepancies, and `alembic check` clean.
2. **PostgreSQL Enum Dependency (`backtest_status_enum`):**
   - Created cleanly before `backtest_runs.status` via `postgresql.ENUM(..., name="backtest_status_enum").create(op.get_bind(), checkfirst=True)` with `create_type=False` on column usage, confirmed in `information_schema.columns` as `data_type='USER-DEFINED'`, `udt_name='backtest_status_enum'`, `column_default="'PENDING'::backtest_status_enum"`.
   - Dropped in `downgrade()` only after `op.drop_column("backtest_runs", "status")` and `ck_backtest_runs_failed_no_final_value`.
3. **Foreign Keys & Deletion Cascades:**
   - `fk_backtest_runs_user_id`: `backtest_runs.user_id -> users.id` (`ON DELETE CASCADE`, named explicitly for safe `downgrade()`).
   - `backtest_equity_points_backtest_id_fkey`: `backtest_equity_points.backtest_id -> backtest_runs.id` (`ON DELETE CASCADE`).
   - Existing `backtest_trades`: retains `backtest_id -> backtest_runs.id` (`CASCADE`) and `instrument_id -> instruments.id` (`CASCADE`). Note: `AuditLog` holds no FK to `backtest_runs`, preserving audit history across run deletions.
4. **Indexes & Uniqueness:**
   - `backtest_runs`: `ix_backtest_runs_strategy`, `ix_backtest_runs_user_created` `(user_id, created_at)`, `ix_backtest_runs_user_status` `(user_id, status)`, `ix_backtest_runs_repro_hash` `(reproducibility_hash)`, partial unique `uq_backtest_runs_user_idempotency_key` `(user_id, idempotency_key) WHERE idempotency_key IS NOT NULL`.
   - `backtest_trades`: `ix_backtest_trades_run`, `ix_backtest_trades_instrument_entry` `(instrument_id, entry_date)`, `uq_backtest_trades_run_seq` `UNIQUE(backtest_id, lot_sequence)`.
   - `backtest_equity_points`: `ix_backtest_equity_points_run_date` `(backtest_id, trading_date)`, `uq_backtest_equity_points_run_date` `UNIQUE(backtest_id, trading_date)`. *(Informational note: `(backtest_id, trading_date)` is already indexed via the unique constraint's B-tree index; the secondary non-unique index duplicates B-tree storage slightly.)*
5. **Check Constraints (`20` total):**
   - `backtest_runs` (`8`): `ck_backtest_runs_date_order`, `ck_backtest_runs_initial_capital_pos`, `ck_backtest_runs_final_value_nonneg`, `ck_backtest_runs_settlement_nonneg`, `ck_backtest_runs_provenance_tier`, `ck_backtest_runs_no_synthetic_official`, `ck_backtest_runs_tier_flags_consistent`, `ck_backtest_runs_failed_no_final_value`.
   - `backtest_trades` (`9`): `ck_backtest_trades_side`, `ck_backtest_trades_signal_before_entry`, `ck_backtest_trades_exit_after_entry`, `ck_backtest_trades_entry_px_pos`, `ck_backtest_trades_exit_px_pos`, `ck_backtest_trades_qty_pos`, `ck_backtest_trades_split_factor_pos`, `ck_backtest_trades_exit_reason`, `ck_backtest_trades_open_vs_closed_nulls`.
   - `backtest_equity_points` (`3`): `ck_backtest_equity_points_balances_nonneg`, `ck_backtest_equity_points_flows_nonneg`, `ck_backtest_equity_points_benchmark_pos`.
6. **Numeric Precision Changes:**
   - Widened `backtest_trades.charges` from `Numeric(12, 4)` -> `Numeric(16, 6)` matching `FEE_QUANT` (`1e-6`). Added `Numeric(16, 6)` fee/slippage columns (`total_charges`, `total_slippage`, `slippage`, `brokerage`, `stt`, `exchange_charges`, `sebi_fee`, `gst`, `stamp_duty`, `other_charges`, `charges_inr`, `slippage_inr`), `Numeric(16, 4)` raw/benchmark prices, `Numeric(18, 4)` equity benchmark (`benchmark_value`), `Numeric(16, 8)` `split_factor`, and `Numeric(20, 2)` INR cash/NAV/basis/dividend columns.

---

## 4. Downgrade Behavior & Data/Precision Loss Assessment

`downgrade()` cleanly reverses schema structure (`33c8a72e4933 -> 58e28da1e0db`, already verified round-trip on `stockpile_test_db`), **but is intentionally destructive for Stage 1.3 data**:
- **Destroyed Tables/Columns:** Drops `backtest_equity_points` in full; drops all `52` columns added to `backtest_runs` (removing `user_id`, strategy/universe/cost/slippage/risk configs, provenance/batch IDs, reproducibility hashes, error/validation reports, and event logs); drops all `18` columns added to `backtest_trades` (removing FIFO lot lineage, split factors, fee breakdown, holding days, exit reasons).
- **Precision Truncation:** `backtest_trades.charges` reverts from `Numeric(16, 6)` to `Numeric(12, 4)` via `postgresql_using="charges::numeric(12,4)"`, permanently rounding sub-`0.0001` statutory charge digits (`1e-5`, `1e-6`) on any existing post-migration rows, and `downgrade()` will fail if any existing row has `abs(charges) >= 10^8` (`Numeric(12, 4)` overflow).

---

## 5. Classified Findings Summary

| Severity | Scope | Finding & Exact Location | Remediation Required Before Empty `stockpile_db` Migration? |
| :--- | :--- | :--- | :--- |
| **Critical** | — | None identified for empty canonical databases. | — |
| **High** | — | None identified for empty canonical databases. | — |
| **Medium** | General / Populated DB Portability | `13` added `NOT NULL` columns without `server_default` (`backtest_runs`: `user_id`, `methodology_version`, `ca_methodology_version`, `cost_model_version`, `slippage_model_version`, `reproducibility_hash`; `backtest_trades`: `lot_sequence`, `symbol`, `signal_date`, `raw_entry_price`, `entry_quantity`, `remaining_cost_basis`, `exit_reason`) plus `backtest_trades.charges` `SET NOT NULL` will fail `upgrade()` with `NotNullViolation` if any legacy rows exist in a populated database. | **No** for currently empty `stockpile_db` (0 rows verified). **Yes** if ever deployed to a populated legacy installation (would require archival or explicit backfill policy; never invent fake `user_id`/hashes). |
| **Low** | Downgrade Precision & Redundant Index | (1) `downgrade()` rounds `backtest_trades.charges` from `Numeric(16, 6)` -> `Numeric(12, 4)` (rounds away 5th/6th decimal digits on downgrade and errors if `>= 10^8`). (2) `backtest_equity_points` creates both `uq_backtest_equity_points_run_date` (`UNIQUE(backtest_id, trading_date)`) and non-unique `ix_backtest_equity_points_run_date` on the same `(backtest_id, trading_date)` column order. | **No.** Documented as expected downgrade precision truncation and minor redundant index. |
| **Informational** | Migration Mechanics & Lineage | (1) Predecessor `stockpile_db` at `58e28da1e0db` and `stockpile_test_db` at `33c8a72e4933` both have `0` rows across all domain tables (`28` and `29` tables respectively). (2) `downgrade()` destroys all post-migration Stage 1.3 data (`backtest_equity_points`, new `backtest_runs` & `backtest_trades` columns). (3) `instrument_id` FKs on `backtest_trades` retain `ON DELETE CASCADE` from `52711de87331`; `backtest_runs.user_id` uses `ON DELETE CASCADE`; `AuditLog` has no FK cascade so deletion logs remain intact. | **No.** Keep standard pre-migration `pg_dump` backup + post-migration `alembic check` + table count check during authorized execution. |

---

## 6. Verification Scope Check

- **`stockpile_db` State (At Pre-Authorization Review):** Confirmed untouched at `58e28da1e0db` (`28` domain tables, `9` enum types, `0` rows).
- **No Code/Migration Edits Performed During Review:** Zero source, test, or migration files altered during this review pass.

---

## 7. Post-Authorization Execution Addendum (`stockpile_db` Migrated to `33c8a72e4933`)

Following explicit user authorization on `2026-11-30`:
1. **Fresh Backup Verified:** `C:\Users\lenovo\.gemini\antigravity\brain\9cc994ee-1985-4063-a740-7b5783598095\scratch\stockpile_db_58e28da1e0db.dump` (`106,827` bytes, `PGDMP` header, `264` TOC entries verified via `pg_restore.exe -l`).
2. **Pre-Migration Guard:** Confirmed `current_database() == 'stockpile_db'`, `alembic == '58e28da1e0db'`, `28` domain tables, `0` rows across every domain table immediately prior to DDL.
3. **Upgrade Applied (`stockpile_db` ONLY):** `alembic upgrade head` completed `58e28da1e0db -> 33c8a72e4933 (stage13_backtest_persistence)` (no downgrade executed on `stockpile_db`).
4. **Post-Migration Verification:**
   - `stockpile_db`: `33c8a72e4933 (head)`, `alembic check` -> `No new upgrade operations detected.`, `29` domain tables, `10` PostgreSQL enum types (`backtest_status_enum` present), `0` leaked rows, zero ORM metadata/constraint/index/FK differences.
   - `stockpile_test_db`: preserved at `33c8a72e4933 (head)`, `alembic check` clean, `0` leaked rows; `stockpile` (`8,279,743` bytes) and `munchly` (`10,147,519` bytes) verified untouched.
   - Full test suite & static checks re-run passing (`pytest tests/ -q`: `212 passed in 21.67s`; `ruff`: `All checks passed!`; `mypy`: `Success: no issues found in 89 source files`; `compileall`: exit `0`).
