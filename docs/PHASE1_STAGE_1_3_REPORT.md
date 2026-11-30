# Phase 1 Stage 1.3 Report — Deterministic Backtesting Engine, Persistence & Integration

**Date:** 2026-11-30  
**Stage Status:** **COMPLETE** *(Workstreams 3, 4, 5 & Authorized `33c8a72e4933` DB Migration Verified; Workstream 6 Documentation Closure Complete)*  
**Alembic Revision:** `33c8a72e4933 (head)` on both `stockpile_db` (`0` rows) and `stockpile_test_db` (`0` rows)  
**Independent QA Verdict (`qa-security-engineer`):** **`GO / APPROVED`** *(Workstream 3, Workstream 4, Migration Review, and Workstream 5 all approved; Workstream 5 final: `0 CRITICAL`, `0 HIGH`, `0 MEDIUM`, `2 LOW`, `2 INFO`)*  
**Operating Mode Invariant:** `PAPER` (`INR 5,000` default initial capital; no live execution, leverage, short selling, derivatives, or external provider fallback)

---

## A. Executive Summary

Phase 1 Stage 1.3 designed, implemented, persisted, migrated, and end-to-end verified StockPile's deterministic, zero-look-ahead Indian equity (`NSE`/`BSE`) delivery backtesting subsystem over the Stage 1.1 survivorship-free universe and Stage 1.2 causal corporate-action/point-in-time data foundations. Stage 1.3 replaces Stage 0.x placeholder `/api/v1/backtests/` stubs with a reproducible chronological engine, user-owned PostgreSQL persistence, authenticated API contracts, and live multi-layer integration verification.

| Workstream | Scope & Deliverables | Status & Independent Review |
| :--- | :--- | :--- |
| **Workstreams 1 & 2** *(Pre-Implementation Governance)* | Read-only architecture/methodology audit (Workstream 1) establishing 7 methodology decisions and mandatory calendar/reproducibility rules (Workstream 2). *(No standalone Workstream 1/2 markdown report files exist in `docs/`.)* | Approved by user before Workstream 3 |
| **Workstream 3** ([WORKSTREAM_3_REPORT.md](./PHASE1_STAGE_1_3_WORKSTREAM_3_REPORT.md)) | Core chronological next-open engine (`backend/app/backtesting/`), `CostSchedule`, causal circuit/`ADV_20` gates, `T+1` settlement, FIFO lots, ex-date dividend receivables, fail-closed CAs/delistings, `RiskEngine` gates, `BacktestMetrics` reconciliation, `34` unit/causality/DB tests (`207` total tests passing). | **COMPLETE** (`qa-security-engineer`: **GO / APPROVED** after remediation of initial findings) |
| **Workstream 4 & Authorized Migration** ([WORKSTREAM_4_REPORT.md](./PHASE1_STAGE_1_3_WORKSTREAM_4_REPORT.md), [MIGRATION_REVIEW.md](./PHASE1_STAGE_1_3_MIGRATION_REVIEW.md)) | Alembic migration `33c8a72e4933`, ORM models (`BacktestStatus`, `BacktestRun`, `BacktestTrade`, `BacktestEquityPoint`), `BacktestService`, `/api/v1/backtests/*` API with ownership/IDOR & idempotency enforcement, `OPEN_AT_END` `entry_quantity` display fix, daily `positions` snapshots, `5` persistence/API/DB tests (`212` total tests passing); pre-backup & zero-row verified migration of `stockpile_db`. | **COMPLETE** (`qa-security-engineer`: **GO / APPROVED**; migration safety review: **GO**) |
| **Workstream 5** ([WORKSTREAM_5_REPORT.md](./PHASE1_STAGE_1_3_WORKSTREAM_5_REPORT.md)) | Live `uvicorn` + PostgreSQL end-to-end integration verification (`tests/test_stage13_e2e_integration.py`, `41` Stage 1.3 tests, `214` total tests passing), cross-layer accounting reconciliation, replay, IDOR, failure paths, `PAPER` guardrails, and zero-leak DB verification. Zero runtime defects uncovered. | **COMPLETE** (`qa-security-engineer`: **GO / APPROVED**, `2 LOW`, `2 INFO`) |
| **Workstream 6** *(Current Closure)* | Consolidated Stage 1.3 report and closure updates to [PROJECT_STATE.md](./PROJECT_STATE.md), [DECISIONS.md](./DECISIONS.md) (`ADR-017`), and [TODO.md](./TODO.md) with no code, test, config, or DB changes. | **COMPLETE** (Documentation closure only) |

---

## B. Finalized Methodology

Stage 1.3 implements all seven user-approved methodology decisions and both mandatory calendar/reproducibility invariants deterministically in Python/`Decimal`:

1. **Versioned Indian Delivery Cost Schedule (`india_delivery_configurable_v1` default; `stage05_paper_v1` compatibility):**
   - Implemented in [costs.py](../backend/app/backtesting/costs.py) (`COST_SCHEDULE_EFFECTIVE_DATE = date(2024, 10, 1)`, `ROUND_HALF_UP` at `FEE_QUANT = Decimal("0.000001")`).
   - `india_delivery_configurable_v1` parameterizes configurable BUY/SELL STT (`0.10%` research default), exchange transaction charge assumption (`0.00307%`), SEBI turnover fee (`0.0001%`), `18%` GST on brokerage/exchange/SEBI fees, buy-side stamp duty (`0.015%`), explicit brokerage policy (`zero`, `flat`, `capped_pct`, `floor_pct`), and optional sell-side DP charge (`dp_charge_per_sell_inr`).
   - Flagged explicitly with `is_verified_exchange_tariff=False` and `COST_ASSUMPTION_NOTICE`: default tariff parameters are configurable research assumptions, **not** authoritative verified exchange/broker schedules. `stage05_paper_v1` (`0%` buy STT, `0.10%` sell STT, `0.00345%` exchange charges) is retained for compatibility with Stage 0.5 `PaperBroker`.
2. **`T+1` Settlement & Strict Cash Sufficiency:**
   - Default `settlement_lag_days=1`; sale proceeds remain in `unsettled_cash` until `credit_date <= t_k` and are strictly unavailable for same-day purchases whenever `settlement_lag_days >= 1`.
   - Orders lacking sufficient `settled_cash` are rejected (`OrderRejectReason.INSUFFICIENT_CASH`) — never automatically downsized.
3. **Causal Circuit-Band, Liquidity & Next-Open Execution Checks:**
   - Signals emitted strictly after close of session $t_k$ queue for $t_{k+1}$ opening fill (`T_close_signal_to_T_plus_1_open`), with final-session signals expiring (`OrderRejectReason.END_OF_BACKTEST`).
   - Missing bars, `is_suspended`, and zero volume reject cleanly. Causal circuit checks (`open >= upper_circuit` blocks BUY; `open <= lower_circuit` blocks SELL) and circuit-clamped slippage (`fixed_bps` and `volume_impact`) run without inspecting future bar highs/lows/closing volume.
   - Trailing liquidity uses causal split-adjusted `ADV_20[t_{k-1}]` (`INSUFFICIENT_ADV`, `PARTICIPATION_CAP`, and `min_adv_shares` on BUY); under `volume_impact` slippage, missing causal `ADV_20` rejects cleanly rather than raising unhandled errors. In `index_constituents` mode, post-exit `SELL` remains permitted so exiting constituents are not trapped.
4. **FIFO Lot Accounting, Partial Exits & `OPEN_AT_END` Treatment:**
   - [execution.py](../backend/app/backtesting/execution.py) tracks sequential buy lots (`lot_sequence`) and closes partial/full exits in strict FIFO order. Reverse splits reallocate surviving cost basis, granular fees, slippage, and `orig_entry_quantity_remaining` cleanly across surviving lots (`needs_reallocation = frac_shares > 0 or len(surviving_pairs) < len(lots)`).
   - Unclosed end-of-run positions are recorded as `ExitReason.OPEN_AT_END` with `exit_date=None`, `exit_price=None`, `pnl=None`, `holding_days=None`, rounded surviving original share count on `entry_quantity`, and are excluded from closed-trade `win_rate` and `profit_factor`.
5. **Dividend Receivables & Pre-Split Accrual Convention:**
   - Ex-date dividend entitlements accrue into `DividendReceivable` on pre-split holdings **before** same-day `SPLIT`/`BONUS` scaling, then transfer from `dividend_receivable` into `settled_cash` on settlement (`record_date` else `ex_date`). Fractional split remainders settle in cash at causal reference prices.
   - Because dividend-inclusive portfolio NAV is compared against price-return index series (`PRI`), runs accruing dividends emit explicit `PRI_VS_TRI_NOTE` warnings.
6. **Fail-Closed Unsupported Corporate Actions & Unresolved Delistings:**
   - Unsupported `RIGHTS` or `MERGER` corporate actions in the backtest window/universe fail the run cleanly before simulation (`RunStatus.FAILED` with `failure_details.reason = "UNSUPPORTED_ACTION"`).
   - On an instrument's final tradable session before delisting, non-suspended positive-volume closes force `ExitReason.FORCED_DELISTING`; suspended or missing-close delistings raise `UnresolvedBacktestError` and fail the run cleanly (`RunStatus.FAILED`, `"UNRESOLVED_DELISTING"`) without fabricating `INR 0.00` recovery values.
7. **`INR 5,000` Default Capital & `RiskEngine` Gates:**
   - Default `initial_capital` is `INR 5,000` with `RiskEngine` hard gates enabled (`enforce_risk_gates=True`, `[0, 100]` percentage-point thresholds). Larger research capital is explicitly configurable; setting `enforce_risk_gates=False` emits `UNCONSTRAINED_RESEARCH` and records `validation_report["unconstrained_research"] = True`.

### Calendar, Point-in-Time Discipline & Reproducibility Metadata
- **Observed-Session Historical Calendar:** `resolve_trading_sessions` builds the simulation calendar directly from observed DB market sessions (filtering `is_synthetic=True` rows out unless explicitly opted in), avoiding extrapolation outside NSE 2024–2027 holiday tables.
- **Strict Anti-Look-Ahead Guard:** `PointInTimeMarketView` (`LOOKAHEAD_GUARD_VERSION = "pit-slicer-v1.0"`) exposes bars $\le t_k$, computes causal adjustments strictly up to $t_k$, enforces inclusive `[listed_date, delisted_date]` lifecycle dates (without reading mutable `Instrument.active`) and half-open `[effective_from, effective_to)` index membership, and filters fundamentals strictly by `published_at IS NOT NULL` + `15:30 IST` effective session cutoff via `IndianMarketCalendar.next_trading_day`.
- **Reproducibility Metadata:** Persists `methodology_version` (`"backtest-engine-v1.0"`), `ca_methodology_version` (`"ca-replay-v1.0"`), `cost_model_version`, `slippage_model_version`, SHA-256 `reproducibility_hash`, full `config`, `execution_assumptions`, `dataset_provenance`, `data_batch_ids`, and `validation_report` enabling bit-identical DB reconstruction via `reconstruct_backtest_config`.

---

## C. Architecture & Implementation Summary

- **Chronological Engine (`backend/app/backtesting/`):**
  - `types.py` (immutable PIT market records, `BacktestConfig`, `UniverseSpec`, `CostConfig`, `SlippageConfig`, FIFO & daily ledger dataclasses), `costs.py` (`CostSchedule`, `CostBreakdown`, `SlippageModel`), `data_loader.py` (`load_historical_dataset_from_db`, `resolve_trading_sessions`, `PointInTimeMarketView`), `execution.py` (`PortfolioLedger`, `ExecutionSimulator`, `UnresolvedBacktestError`), `strategies.py` (`buy_and_hold`, `sma_crossover`, `rsi_mean_reversion`, `momentum_top_n`, `technical_score`), `metrics.py` (`compute_backtest_metrics`), and `engine.py` (`BacktestEngine`).
  - Each session $t_k$ runs deterministically in 7 stages: settlement -> pre-open CA/split/dividend replay -> causal PIT snapshot -> `T+1` open execution -> delisting close force-exit -> close mark-to-market & paise-exact NAV conservation check -> $t_k$-close signal generation.
- **Metrics & Risk Alignment:**
  - `metrics.py` and [manager.py](../backend/app/portfolio/manager.py) (`BacktestMetrics`) align annualized volatility (`ddof=1`), Sharpe, full-sample LPM2 Sortino, initial-capital-anchored drawdown, Calmar, benchmark CAGR / active spread, Beta, Jensen's Alpha, and null-safe `profit_factor` with Stage 0.3 `RiskEngine` definitions, and API risk threshold inputs map `1:1` (`[0, 100]`) to `RiskEngine`.
- **Persistence, API & Security (`Workstream 4`):**
  - **ORM Models ([backtest.py](../backend/app/database/models/backtest.py), [user.py](../backend/app/database/models/user.py), [models/\_\_init\_\_.py](../backend/app/database/models/__init__.py)):** Added `BacktestStatus` (`PENDING`, `RUNNING`, `COMPLETED`, `FAILED`, `CANCELLED`), `BacktestRun`, `BacktestTrade`, and `BacktestEquityPoint` (daily cash, unsettled/receivable, invested, benchmark, and close `positions` snapshot).
  - **Service & Routers ([backtest_service.py](../backend/app/services/backtest_service.py), [backtests.py](../backend/app/api/backtests.py), [schemas.py](../backend/app/api/schemas.py), [endpoints.py](../backend/app/api/endpoints.py), [main.py](../backend/app/main.py)):** Replaced Stage 0.x placeholder routes with persistent endpoints (`POST /api/v1/backtests/`, `GET /`, `GET /{id}`, `GET /{id}/trades`, `GET /{id}/equity-curve`, `GET /{id}/status`, `DELETE /{id}`), strict Pydantic v2 validation (`extra="forbid"`, `le=Decimal("1000000")` monetary fee caps, `[0, 100]` risk bounds, exact `Decimal` JSON strings), `asyncio.to_thread` execution offload, and `AsyncSession` savepoint/rollback safety.
  - **Ownership, IDOR, Idempotency & `PAPER` Mode Guards:** Every read/delete filters at PostgreSQL (`BacktestRun.id == backtest_id AND BacktestRun.user_id == user_id`), returning uniform `404` across missing or foreign IDs; `Idempotency-Key` uniqueness scopes to `(user_id, idempotency_key)` with `request_hash` verification (`409` on payload conflict); `AuditLog` persists lifecycle events (`BACKTEST_COMPLETED`, `BACKTEST_FAILED`, `BACKTEST_DELETED`); `BacktestModeError` (`403`) blocks non-`PAPER` execution.

---

## D. Database Migration (`58e28da1e0db -> 33c8a72e4933`)

- **Migration File:** [33c8a72e4933_stage13_backtest_persistence.py](../backend/migrations/versions/33c8a72e4933_stage13_backtest_persistence.py) upgrades `58e28da1e0db -> 33c8a72e4933`, adding `backtest_status_enum`, `70` columns across `backtest_runs` (`52`) and `backtest_trades` (`18`), widening `backtest_trades.charges` (`Numeric(12, 4)` -> `Numeric(16, 6)` `NOT NULL`), creating `backtest_equity_points`, and enforcing `20` PostgreSQL `CHECK` constraints across the 3 tables (`29` domain tables and `10` PostgreSQL enum types total).
- **Test DB Verification (`stockpile_test_db`):** Pre-migration `pg_dump -F c` backup (`stockpile_test_db_58e28da1e0db.dump`, `106,868` bytes) followed by full `upgrade -> current/check -> downgrade 58e28da1e0db -> upgrade head -> check` round-trip verified ORM/DB schema parity cleanly during Workstream 4 while keeping `stockpile_db` untouched until separate review and authorization.
- **Authorized Main DB Migration (`stockpile_db`):** Following read-only [PHASE1_STAGE_1_3_MIGRATION_REVIEW.md](./PHASE1_STAGE_1_3_MIGRATION_REVIEW.md) (`GO`) and explicit user authorization (`2026-11-30`), a fresh `pg_dump -F c` backup (`stockpile_db_58e28da1e0db.dump`, `106,827` bytes, `PGDMP`, `264` TOC entries verified via `pg_restore.exe -l`) and immediate zero-row confirmation across all `28` domain tables preceded `alembic upgrade head` (`58e28da1e0db -> 33c8a72e4933`) on `stockpile_db` without downgrade. Post-migration verification confirmed `33c8a72e4933 (head)`, clean `alembic check`, `29` domain tables, `10` enums, `0` rows, and untouched sibling databases (`stockpile`: `8,279,743` bytes; `munchly`: `10,147,519` bytes). *(Backup/DB credentials are never stored or exposed in repository documentation.)*

### Preserved Migration Review Limitations
1. **Populated-Installation Compatibility (`MEDIUM` for general portability):** `33c8a72e4933` adds `13` `NOT NULL` columns without `server_default` (e.g., `backtest_runs.user_id`, version columns, `reproducibility_hash`; `backtest_trades.lot_sequence`, `symbol`, `signal_date`, `raw_entry_price`, `entry_quantity`, `remaining_cost_basis`, `exit_reason`) plus `backtest_trades.charges SET NOT NULL`. Any populated legacy installation would require an explicit backfill or archival plan before upgrading.
2. **Destructive & Precision-Truncating `downgrade()`:** Rolling back from `33c8a72e4933 -> 58e28da1e0db` drops `backtest_equity_points`, all Stage 1.3 columns, and truncates/rounds `backtest_trades.charges` back to `Numeric(12, 4)`; downgrade must not be executed once Stage 1.3 data is persisted.
3. **Redundant Equity-Point Index:** `backtest_equity_points` retains both unique `uq_backtest_equity_points_run_date` and non-unique `ix_backtest_equity_points_run_date` on `(backtest_id, trading_date)`.

---

## E. Integration & Verification Results

Workstream 5 executed [test_stage13_e2e_integration.py](../tests/test_stage13_e2e_integration.py) strictly against `stockpile_test_db` across the full live HTTP path (`Stage 1.1/1.2 ingestion -> authenticated FastAPI/Uvicorn -> BacktestService -> historical data loader -> BacktestEngine -> PostgreSQL -> API response`), confirming accounting conservation, T+1 settlement, dividend/split replay, post-index-exit `SELL`, `Idempotency-Key` replay/`409`, deterministic DB-reconstruction replay, two-user `404` IDOR isolation, fail-closed negative runs, `DELETE` cascade + `AuditLog`, and `PAPER` guardrails with zero runtime defects. Test-database writes during round-trip/E2E testing remained strictly isolated from canonical `stockpile_db` (`0` writes during all Workstream 5 tests; single authorized forward migration only).

| Verification Check | Primary Result | Independent QA Result | Status |
| :--- | :--- | :--- | :--- |
| Full backend test suite (`.\.venv\Scripts\python.exe -m pytest tests\ -q`) | `214 passed in 45.68s` (`0` failed, `0` skipped) | `214 passed in 45.42s` (`0` failed, `0` skipped) | PASS |
| Stage 1.3 targeted tests (`e2e` + `api` + `backtesting`) | `41 passed in 22.36s` (`0` skipped) | `41 passed in 23.30s` (`0` skipped) | PASS |
| Mypy (`.\.venv\Scripts\mypy.exe --explicit-package-bases backend\app`) | `Success: no issues found in 89 source files` | `Success: no issues found in 89 source files` | PASS |
| Compileall (`.\.venv\Scripts\python.exe -m compileall -q backend ml tests`) | Exit `0` | Exit `0` | PASS |
| Ruff (all 14 Stage 1.3 created/modified files/dirs) | `All checks passed!` (exit `0`) | `All checks passed!` (exit `0`) | PASS |
| Repo-wide Ruff (`ruff check backend tests`) | `64` pre-existing findings in untouched Phase 0 files | *(Not claimed repo-wide clean)* | PRE-EXISTING DEBT |
| `stockpile_db` Alembic & zero-leak check | `33c8a72e4933 (head)`, `alembic check` clean, `29` domain tables `non_empty=[]` | `33c8a72e4933 (head)`, `alembic check` clean, `29` domain tables `non_empty=[]` | PASS |
| `stockpile_test_db` Alembic & zero-leak check | `33c8a72e4933 (head)`, `alembic check` clean, `29` domain tables `non_empty=[]` | `33c8a72e4933 (head)`, `alembic check` clean, `29` domain tables `non_empty=[]` | PASS |
| Legacy DBs (`stockpile` / `munchly`) | `8,279,743` / `10,147,519` bytes | `8,279,743` / `10,147,519` bytes (`0` / `35` tables) | UNTOUCHED |

---

## F. Independent QA Summary & Preserved Observations

Independent read-only `qa-security-engineer` audits approved Workstream 3 (`GO / APPROVED`), Workstream 4 (`GO / APPROVED`), the `33c8a72e4933` Migration Safety Review (`GO` for empty `stockpile_db`), and Workstream 5 (**`GO / APPROVED`**, `0 CRITICAL`, `0 HIGH`, `0 MEDIUM`, `2 LOW`, `2 INFO`).

The four Workstream 5 non-blocking QA observations remain open and explicitly documented:
1. **`[LOW]` Sequential Pytest Cleanup Assumption:** `seed_ws5_fixture` / `cleanup_ws5_fixture` use fixed synthetic identifiers (`E2E_SOURCE`, `E2E_EMAILS`, `E2E_ISINS`); parallel execution (`pytest -n`) is not established as safe.
2. **`[LOW]` Indirect `PaperTradingService` & Fallback Coverage in WS5 E2E File:** `test_paper_mode_guard_blocks_live_execution_and_external_fallback` tests `Settings`, `BacktestService` `LIVE` rejection, `/health`, and `stockpile_db` `backtest_runs == 0`, while direct `PaperTradingService` and live `/api/v1/analysis/*` external-fallback checks rely on existing coverage in `tests/test_paper_trading_and_stage05.py` and `tests/test_analysis_integration.py` (and full 29-table empty checks were verified independently via DB inspection).
3. **`[INFO]` Fundamental Revision Verification Split:** Workstream 5 E2E exercises multi-revision `Fundamental` ingestion (`ingest_fundamentals`) at DB loader ingress, while PIT `15:30 IST` filtering assertions remain covered in [test_stage13_backtesting.py](../tests/test_stage13_backtesting.py#L406-L442).
4. **`[INFO]` Alembic Working-Directory `.env` Resolution:** Running `alembic` with `cwd=backend` requires setting `ALEMBIC_DATABASE_URL` or invoking from repository root (`alembic -c backend/alembic.ini`) per `ADR-010`.

---

## G. Limitations & Disclaimers

- **No Approved Production Market-Data Provider:** No external or exchange market-data provider has been selected, licensed, approved, or integrated; `ANALYSIS_ALLOW_PROVIDER_FALLBACK=false` and `YFINANCE_ENABLED=false` remain enforced in verified test runs and `PRODUCTION` blocks external feeds unconditionally.
- **Synthetic & Unverified Research Inputs:** `is_synthetic=True` and `local_unverified` datasets are not real institutional market data; synthetic backtest results exist solely to verify determinism, accounting invariants, and causal execution rules and **do not** establish real investment performance.
- **No Performance, Execution, or Profitability Claims:** Nothing in Phase 1 Stage 1.3 constitutes evidence of future returns, production execution quality, slippage accuracy under live order books, or live profitability; SEBI compliance, regulatory review, official data licensing, and production readiness (`P3`) remain future work.
- **Fee Schedule & Benchmark Basis Disclosure:** Default `india_delivery_configurable_v1` fee parameters (`is_verified_exchange_tariff=False`, `dp_charge_per_sell_inr=0.00`) represent configurable research defaults rather than authoritative broker/exchange tariff tables; benchmark comparisons track dividend-inclusive portfolio NAV against `PRI` index levels (`PRI_VS_TRI_NOTE`).
- **Operational Scaling Bounds & Host Constraints:** `all_eligible` and `index_constituents` universes currently lack the `<= 500` instrument guard enforced on `explicit_instruments`; `POST /api/v1/backtests/` runs `BacktestEngine` inside `asyncio.to_thread` within the HTTP request lifecycle; `64` pre-existing Phase 0 Ruff findings remain outside Stage 1.3 files; and Docker Compose runtime validation remains unverified on this host (`docker` unavailable).

---

**Next Stage:** **Phase 1 Stage 1.4 — Multi-Stock Quantitative Factor Research & Statistical Validation (Awaiting Authorization)**.
