# Phase 1 Stage 1.3 — Workstream 3 Report (Core Chronological Backtesting Engine)

**Status:** COMPLETE (`qa-security-engineer`: **GO / APPROVED**)  
**Stage & Workstream:** Phase 1 Stage 1.3, Workstream 3 — Core Chronological Backtesting Engine  
**Trading Mode Invariant:** `PAPER` (`INR 5,000` default initial capital; no live trading, derivatives, or leverage)

---

## 1. Executive Summary

Workstream 3 delivers a deterministic, zero-look-ahead, chronological Indian-equity (`NSE`/`BSE`) delivery backtesting engine under `backend/app/backtesting/`, reconciles `BacktestMetrics` in `backend/app/portfolio/manager.py` with Stage 0.3 `RiskEngine` statistical definitions, and verifies all seven approved methodology decisions and both mandatory calendar/reproducibility rules across 34 targeted tests in `tests/test_stage13_backtesting.py`.

All scope boundaries for Workstream 3 were strictly respected:
- No Alembic migrations or SQLAlchemy ORM schemas modified (`58e28da1e0db (head)` intact).
- No API routers/schemas (`backend/app/api/*`) or frontend (`frontend/*`) modified.
- No database records written outside rolled-back async transactions on `stockpile_test_db`.

---

## 2. Files Created & Modified

### Created (`backend/app/backtesting/` & `tests/`)
1. `backend/app/backtesting/types.py` — Versioned configuration contracts (`BacktestConfig`, `UniverseSpec`, `CostConfig`, `SlippageConfig`), immutable point-in-time market records (`InstrumentMeta`, `IndexMembershipInterval`, `PriceBar`, `IndexBar`, `CorporateActionEvent`, `FundamentalRecord`, `MarketCapRecord`, `BatchProvenance`, `HistoricalDataset`), FIFO & simulation ledgers (`SignalIntent`, `PendingOrder`, `PositionLot`, `OrderEvent`, `DividendReceivable`, `FIFOTradeRecord`, `EquityPointRecord`, `BacktestRunResult`), and enums (`RunStatus`, `ExitReason`, `OrderRejectReason`). Version constants: `BACKTEST_METHODOLOGY_VERSION = "backtest-engine-v1.0"`, `CA_REPLAY_METHODOLOGY_VERSION = "ca-replay-v1.0"`.
2. `backend/app/backtesting/costs.py` — Exact `Decimal` fee & slippage calculators (`CostSchedule`, `CostBreakdown`, `SlippageModel`, `COST_SCHEDULE_EFFECTIVE_DATE = date(2024, 10, 1)`) supporting default `india_delivery_configurable_v1` and Stage 0.5 parity preset `stage05_paper_v1`, plus circuit-clamped `fixed_bps` and causal ADV-based `volume_impact` slippage.
3. `backend/app/backtesting/data_loader.py` — DB bundle loader (`load_historical_dataset_from_db`), observed-session calendar builder (`resolve_trading_sessions`), fail-closed unsupported CA detector (`find_unsupported_actions_in_window`), conservative dataset provenance verifier (`_derive_dataset_provenance`), and strict causal data accessor (`PointInTimeMarketView`).
4. `backend/app/backtesting/execution.py` — Portfolio state (`PortfolioLedger`), fail-closed exception (`UnresolvedBacktestError`), chronological T+N cash/dividend settlement (`settle_due_balances`), pre-open CA & fractional cash-in-lieu replay (`apply_corporate_actions_pre_open`, `_apply_split_to_lots`), FIFO lot accounting (`open_buy_lot`, `close_sell_fifo`, `build_all_trade_records`), next-open order execution & causal `RiskEngine` validation (`ExecutionSimulator`), and forced delisting handling (`force_delisting_exits_at_close`).
5. `backend/app/backtesting/strategies.py` — Abstract base strategy (`BacktestStrategy`), registry (`ALLOWED_STRATEGIES`, `get_strategy`), and five stateless/causal built-in strategies: `buy_and_hold`, `sma_crossover`, `rsi_mean_reversion`, `momentum_top_n`, and `technical_score`.
6. `backend/app/backtesting/metrics.py` — Unified performance, risk, benchmark, and closed-trade metrics engine (`compute_backtest_metrics`) emitting finite JSON-safe values or explicit `None` + warnings.
7. `backend/app/backtesting/engine.py` — Main deterministic chronological orchestrator (`BacktestEngine`, `LOOKAHEAD_GUARD_VERSION = "pit-slicer-v1.0"`).
8. `tests/test_stage13_backtesting.py` — 34 deterministic unit, causality-canary, end-to-end DB zero-leak, and QA regression tests.

### Modified
1. `backend/app/backtesting/__init__.py` — Re-exported the complete Stage 1.3 backtesting public package interface alongside package exports.
2. `backend/app/portfolio/manager.py` — Reconciled `BacktestMetrics` (`cagr`, `volatility`, `sharpe_ratio`, `sortino_ratio`, `profit_factor`, `compute_all`) with Stage 0.3 `RiskEngine` definitions (`ddof=1`, full-sample LPM2 Sortino, `profit_factor=None` when zero losing closed trades, zero `NaN`/`Inf` outputs) while preserving existing Stage 0.5 `PaperBroker` and `IndianTradingCosts` contracts (`stt_buy=0` default).

---

## 3. Architecture & Methodology Compliance

### Daily Chronological Loop (`BacktestEngine.run`)
For each observed market session $t_k \in \text{sessions}$:
1. **Settlement (`ledger.settle_due_balances`)**: Settles T+N SELL cash buckets and dividend receivables whose `credit_date <= t_k` into `settled_cash`.
2. **Pre-open Corporate Actions (`ledger.apply_corporate_actions_pre_open`)**: Replays valid actions with $t_{k-1} < \text{ex\_date} \le t_k$. Same-day `DIVIDEND` entitlements accrue to `DividendReceivable` on pre-split holdings **before** `SPLIT`/`BONUS` quantity scaling. Fractional split remainders settle in cash using causal prior-close / split-adjusted reference price and adjust surviving lot cost basis & fees via `surviving_scale`.
3. **Causal Market Snapshot (`PointInTimeMarketView`)**: Exposes OHLCV only for dates $\le t_k$, causal split-adjusted/total-return OHLCV computed strictly over $[-\infty, t_k]$, point-in-time fundamentals filtered by `published_at IS NOT NULL` (`allow_legacy_without_published_at=False`) and Indian market cutoff `15:30 IST`, lifecycle eligibility (`listed_date <= t_k <= delisted_date` without reading mutable `Instrument.active`), and half-open `[effective_from, effective_to)` index membership intervals.
4. **Next-Open Execution (`executor.execute_open_orders`)**: Executes queued $t_{k-1}$-close intents at $t_k$'s opening price (`T_close_signal_to_T_plus_1_open`), scaled by any pre-open split factor on $t_k$. Enforces `BUY` eligibility vs `SELL` exchange tradability (`is_tradable_on_exchange`), non-suspension, positive volume, causal circuit limits (`open >= upper_circuit` blocks BUY; `open <= lower_circuit` blocks SELL; slippage clamped within circuit bounds), causal trailing split-adjusted `ADV_20[t_{k-1}]` (`INSUFFICIENT_ADV` / `PARTICIPATION_CAP` / `min_adv_shares` on BUY), sufficient `settled_cash` (rejects with `INSUFFICIENT_CASH`, never downsizes), and optional `RiskEngine` hard gates (`enforce_risk_gates=True` default).
5. **Delisting Forced Exit (`executor.force_delisting_exits_at_close`)**: If a held position's final tradable session (`next_session is None` or `delisted_date < next_session`) occurs and a valid non-suspended close with positive volume exists, forces exit at $t_k$ close (`ExitReason.FORCED_DELISTING`). Otherwise raises `UnresolvedBacktestError` and fails closed (`RunStatus.FAILED`) rather than inventing `INR 0.00`.
6. **Close Mark-to-Market & Conservation Check**: Computes `portfolio_value = cash_balance + dividend_receivable + invested_value`, verifying exact paise reconciliation (`abs(portfolio_val - reconstructed) <= Decimal("0.01")`) and initial-capital-anchored (`W_0`) drawdown.
7. **Signal Generation (`strat.generate_signals`)**: Generates `SignalIntent`s strictly at $t_k$ close for $t_{k+1}$ open; signals emitted on the final session expire explicitly with `OrderRejectReason.END_OF_BACKTEST`.

### Reproducibility & Methodology Decisions Implemented
- **Decision 1 (`CostSchedule`)**: Defaults to `india_delivery_configurable_v1` (effective `2024-10-01`, `0.10%` BUY/SELL STT assumption, `0.00307%` exchange charges assumption, `0.0001%` SEBI fee, `18%` GST, `0.015%` buy stamp duty, configurable `zero`/`flat`/`capped_pct`/`floor_pct` brokerage, optional `dp_charge_per_sell_inr`), with explicit `is_verified_exchange_tariff=False` and `COST_ASSUMPTION_NOTICE`. Preserves `stage05_paper_v1` (`0%` buy STT, `0.10%` sell STT, `0.00345%` exchange charges) matching `PaperBroker`. All fee calculations use `Decimal` `ROUND_HALF_UP` at `FEE_QUANT` (`1e-6`), `PRICE_QUANT` (`1e-4`), and `CASH_QUANT` (`0.01`).
- **Decision 2 (Settlement)**: `settlement_lag_days=1` default; unsettled proceeds cannot fund same-day BUYs when lag $\ge 1$.
- **Decision 3 (Causal Circuits & Liquidity)**: Next-session high/low/closing volume are never used for fill/sizing decisions; slippage under `volume_impact` rejects with `INSUFFICIENT_ADV` when causal `ADV_20` is absent even if `max_participation_rate=None`.
- **Decision 4 (FIFO Lots)**: Reverse splits cleanly conserve surviving basis, all 9 fee/slippage attributes, and `orig_entry_quantity_remaining` across surviving lots (`needs_reallocation = frac_shares > 0 or len(surviving_pairs) < len(lots)`). Open end-of-run lots remain `OPEN_AT_END` (`exit_date=None`, `pnl=None`) and are excluded from `win_rate` and `profit_factor`.
- **Decision 5 (Dividends)**: Ex-date accrual -> credit-date settlement (`record_date` else `ex_date`), applied pre-split on shared ex-dates.
- **Decision 6 (Unsupported CAs & Delistings)**: Any `RIGHTS` or `MERGER` in the selected historical universe fails the entire run pre-simulation (`RunStatus.FAILED`) with instrument/symbol/ex_date failure details.
- **Decision 7 (Capital & Risk Gates)**: `INR 5,000` default with `RiskEngine` hard gates enabled (`enforce_risk_gates=True`); larger research capital supported; `enforce_risk_gates=False` emits `UNCONSTRAINED_RESEARCH` warning and sets `validation_report["unconstrained_research"] = True`.
- **Mandatory Rules A & B**: Simulation calendar driven strictly by observed market bars (`resolve_trading_sessions` filters synthetic rows when `include_synthetic=False`), while `dataset_provenance`, `execution_assumptions`, and `validation_report` capture full batch IDs, checksums, strategy params, universe definition, cost/slippage/CA versions, and execution rules.

---

## 4. Verification & Independent QA Results

### Post-Final-Edit Test, Lint, Type, & DB Checks
- **Stage 1.3 Tests:** `.\.venv\Scripts\python.exe -m pytest tests\test_stage13_backtesting.py -v` -> **`34 passed in 9.63s`** (QA re-run: `34 passed in 12.53s`)
- **Full Repository Suite:** `.\.venv\Scripts\python.exe -m pytest tests\ -q` -> **`207 passed in 36.20s`** (QA re-run: `207 passed in 32.23s`)
- **Linter (`ruff`):** `.\.venv\Scripts\ruff.exe check backend\app\backtesting backend\app\portfolio\manager.py tests\test_stage13_backtesting.py` -> **`All checks passed!`** (exit `0`)
- **Static Typing (`mypy`):** `.\.venv\Scripts\mypy.exe --explicit-package-bases backend\app` -> **`Success: no issues found in 87 source files`** (exit `0`)
- **Bytecode Compilation:** `.\.venv\Scripts\python.exe -m compileall -q backend ml tests` -> exit **`0`**
- **Alembic State:** `.\.venv\Scripts\alembic.exe -c backend\alembic.ini current` -> **`58e28da1e0db (head)`**; `alembic check` -> **`No new upgrade operations detected.`**
- **PostgreSQL Zero-Leak Check:** Both `stockpile_db` and `stockpile_test_db` verified at `alembic=[('58e28da1e0db',)]` with `domain_tables=28` and `non_empty=[]`.

### Independent `qa-security-engineer` Audit Verdict
- **Initial Audit:** `NO-GO (CHANGES_REQUIRED)` identifying `1 HIGH` (reverse-split basis/fee reallocation when `frac_shares == 0` or trailing lots floor to 0), `2 MEDIUM` (post-index-exit sell trapping; unhandled `ValueError` on `volume_impact` slippage without `ADV_20`), and `3 LOW` (`min_adv_shares` enforcement, mixed-source `official_feed` provenance check & synthetic session filtering, weekend delisting on `sessions[-1]` / partial-close `entry_quantity` / `final_nav <= 0` CAGR warning / benchmark gap reindexing / stateless `MomentumTopNStrategy`).
- **Final Re-Audit:** **`GO (APPROVED)`** — all `1 HIGH`, `2 MEDIUM`, and `3 LOW` items verified resolved with 8 new passing regression tests in `TestQARegressionsAndHardening`.
- **Non-Blocking `[INFO]` Note:** On end-of-run `OPEN_AT_END` lots ([execution.py#L866](file:///d:/Projects/StockPile/backend/app/backtesting/execution.py#L866)), emitted `entry_quantity` displays `lot.entry_quantity` (immutable original buy lot size) rather than `round(lot.orig_entry_quantity_remaining)` after a lot-merging reverse split or partial close; all financial math (`remaining_cost_basis`, `quantity`, `split_factor`, `realized_pnl`, closed-trade `entry_quantity`) is unaffected.

---

## 5. Known Limitations & Next Workstream (Workstream 4)

### Known Limitations
1. Default `india_delivery_configurable_v1` rates (`is_verified_exchange_tariff=False`) and `dp_charge_per_sell_inr=0.00` represent configurable research assumptions pending live exchange/broker tariff verification.
2. Benchmark comparison pairs portfolio NAV (which includes settled cash dividends) against underlying price index values (`PRI`), flagged automatically with `PRI_VS_TRI_NOTE` whenever dividends accrue.
3. Engine supports long-only whole-share Indian delivery equities; intraday execution, short selling, derivatives, and margin/leverage remain intentionally rejected.

### Remaining Work Before Stage 1.3 Completion (Workstream 4+, Not Yet Authorized)
1. **Workstream 4 — Persistence & API Integration:** Minimal Alembic migration for persisted backtest runs, FIFO trades, assumptions, validation reports, and provenance; user ownership enforcement (`get_current_user`); Pydantic schemas and FastAPI router replacement; migration upgrade/downgrade/upgrade verification on `stockpile_test_db`.
2. **Workstream 5 — Full End-to-End Integration & Verification:** Full cross-layer tests, API contract checks, and independent QA sign-off.
3. **Workstream 6 — Documentation & Stage Closure:** `docs/PHASE1_STAGE_1_3_REPORT.md` plus updates to `docs/PROJECT_STATE.md`, `docs/TODO.md`, and `docs/DECISIONS.md`.
