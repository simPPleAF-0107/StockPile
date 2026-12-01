# StockPile — Phase 1 Stage 1.4 Workstream 3 Completion Report
## Statistical Validation, Continuous Regime HAC, Purged Splits & Level 3 `BacktestEngine` Adapter (`L1_TECHNICAL`)

**Status:** **`WS3 COMPLETE — OWNER REVIEW REQUIRED`** *(strictly technical validation on synthetic fixtures at `L1_TECHNICAL`; zero empirical Indian-market alpha claims)*  
**Independent Specialist Audit Verdicts (Sequential Read-Only):**
- `quant-researcher` (`2602705a...` -> re-audited `8cba916f-00b1-4180-af28-4d9a826246ff`): **`GO`** (`0 Critical · 0 High · 0 Medium · 0 Low · 1 Informational`)
- `qa-security-engineer` (`f7e1f7e0-58e2-4b9b-8f05-ff2bbf5c1178`): **`GO`** (`0 Critical · 0 High · 0 Medium · 1 non-blocking Low · 4 Informational`)

---

## 1. Executive Summary

Workstream 3 delivers the statistical validation engine, causal market-regime dummy HAC regression, purged/embargoed chronological validation and sealed holdout governance, Level 3 `BacktestEngine` integration (`FactorQuintileStrategy` + `L3a` / `EqualWeight` / `L3b` dual evaluation), and causal run-level OHLCV adjustment cache optimization specified in [PHASE1_STAGE_1_4_WORKSTREAM_1_REPORT.md](./PHASE1_STAGE_1_4_WORKSTREAM_1_REPORT.md), while resolving all **5 Low** and **3 Informational** housekeeping items retained in [PHASE1_STAGE_1_4_WORKSTREAM_2_REPORT.md](./PHASE1_STAGE_1_4_WORKSTREAM_2_REPORT.md).

All work strictly respected WS3 boundaries:
- Zero WS4 ORM models, Alembic migrations, PostgreSQL writes (`29` tables at revision `33c8a72e4933` remain empty on both `stockpile_db` and `stockpile_test_db`), FastAPI route changes, frontend edits, LLM order-sizing changes, or `TRADING_MODE` modifications away from `PAPER`.
- Stage 1.3 REST API built-in strategy enumeration (`ALLOWED_STRATEGIES` 5 strategies) and execution semantics (`T+1` cash settlement, `RiskEngine`, fail-closed unresolved delisting & `RIGHTS`/`MERGER` gates) remain completely intact (`41/41` Stage 1.3 tests passing).

---

## 2. Workstream 2 Findings Remediation Matrix

All five Low and three Informational observations from Section 5.3 of [PHASE1_STAGE_1_4_WORKSTREAM_2_REPORT.md](./PHASE1_STAGE_1_4_WORKSTREAM_2_REPORT.md) were resolved and covered by new regression assertions in [test_stage14_ws2_research.py](../tests/test_stage14_ws2_research.py):

| WS2 Item | Location & Change | Resolution Summary |
| :--- | :--- | :--- |
| **Low #1** (`_check_fund_component_readiness` precedence) | [factors.py:541-566](../backend/app/research/factors.py#L541-L566) | Scans **all** `ages` for `> max_age` staleness before acting on `None` (`7 -> 1`), and checks `required_values` (`1`) strictly before `prior_year_values` (`2`). |
| **Low #2** (`beta_252d` quarantine lookback) | [panel.py:987-995](../backend/app/research/panel.py#L987-L995) | Uses `lb_span = max(spec.lookback_sessions, min_history_bars - 1)` (`252` sessions for `beta_252d`), aligning `_wrap_quarantine` with `beta_by_iid` `[t-251, t]`. |
| **Low #3** (multi-year `skipped_q4_fys` fallback) | [fundamentals.py:465-477](../backend/app/research/fundamentals.py#L465-L477) | Checks `any(fy_c in skipped_q4_fys)` and `max(chain_fys) <= latest_annual_fy`, preventing an earlier restated annual fallback (e.g., `FY2021`) from blocking complete next-year `FY2022 Q1..Q4` TTM. |
| **Low #4** (`qual_piotroski` `<5/9` & `NULL` prior) | [fundamentals.py:88-89, 298-315](../backend/app/research/fundamentals.py#L88-L315), [factors.py:965-996](../backend/app/research/factors.py#L965-L996) | Tracks `has_null_published_at_filings` and `has_pit_excluded_annual_filings`; skips future-period rows (`period_end_date > as_of_date`) before setting `has_any_filings=True`; returns `INSUFFICIENT_PIT_AVAILABILITY` (`7`) on `NULL`/excluded prior FY and `MISSING_SOURCE_DATA` (`1`) when fresh consecutive FYs have `<5/9` evaluable line items (cleaner than WS1 Sec 5.1 L175). |
| **Low #5** (quoted inline secrets) | [batches.py:76-80](../backend/app/data/ingestion/batches.py#L76-L80) | Extends `_SECRET_VALUE_RE` to redact single/double-quoted inline keys and string values (`secret_key="QUOTED_XYZ"`, `{"api_token": "JSON_SECRET"}`) while leaving non-secret pairs untouched. |
| **Info #1** (`_NON_INR_HEADER_HINT_RE` plurals) | [batches.py:81-86](../backend/app/data/ingestion/batches.py#L81-L86) | Adds `lacs?` and `crs?` plural unit patterns (`revenue_in_crs`, `ebitda_lacs`). |
| **Info #2** (`_compute_panel_reproducibility_hash` scope) | [panel.py:530-555](../backend/app/research/panel.py#L530-L555) | Adds `universe`, `return_convention`, `min_adv_20`, `min_adtv_20_inr`, `ic_min_n`, `quintile_min_n`, `max_exit_wait_sessions`, `require_explicit_inr_unit`, and `max_fundamental_age_override` to summary payload. |
| **Info #3** (`bar_t.is_synthetic` gate defense-in-depth) | [factors.py:156-158, 458-460](../backend/app/research/factors.py#L156-L460) | Treats `bar_t` as unavailable (`None`) when `include_synthetic=False` and `bar_t.is_synthetic=True` inside `evaluate_upstream_liquidity_gate` and `_compute_div_yield_ttm`. |

---

## 3. Deliverable File Inventory

### Created Modules & Tests
| Artifact | Lines | Primary Responsibilities |
| :--- | ---: | :--- |
| [stats.py](../backend/app/research/stats.py) | 1,419 | `compute_bartlett_hac_mean_test` (PSD `1/T`, gap grid, `q`), `compute_non_overlapping_ic_analysis`, `evaluate_panel_factor_statistics`, `compute_ic_decay_curve`, `simulate_jt_tranche_quintiles`, `TrialCounterLedger`, `apply_holm_bonferroni`, `apply_benjamini_yekutieli`, `compute_deflated_sharpe_ratio`, `compute_dsr_across_trial_scales`, `run_bartlett_hac_monte_carlo_calibration`, `COST_ASSUMPTION_NOTICE`, `PRI_VS_TRI_NOTE`. |
| [regimes.py](../backend/app/research/regimes.py) | 447 | `label_causal_market_regimes` (`<= t - lag`, `UNKNOWN` warmup), `evaluate_regime_dummy_hac` (continuous ordered-grid OLS, Fejér matrix `1/T` score HAC, per-regime conservative `df_r`, pairwise contrasts, `T_indep,r < 3` suppression). |
| [splits.py](../backend/app/research/splits.py) | 261 | `generate_chronological_splits` (Track A/Track B), `validate_purge_and_embargo` (`purge >= h + 1`, `embargo >= 5`), `assert_fold_causality`, `HoldoutLockRegistry` (one-shot cross-program overlap lock). |
| [backtest_adapter.py](../backend/app/research/backtest_adapter.py) | 416 | `Level3BacktestComparison`, `run_level3_factor_backtest` running dual `L3a` (`INR 10,00,000`), `EqualWeight`, and `L3b` (`INR 5,000`, `enforce_risk_gates=True`, DP stress) through Stage 1.3 `BacktestEngine`. |
| [test_stage14_ws3_stats_and_l3.py](../tests/test_stage14_ws3_stats_and_l3.py) | 671 | Comprehensive 11-test WS3 mathematical, Monte Carlo, regime, split, cache bit-identity/speedup, and L3 execution validation suite. |

### Modified Existing Modules
| Module | Lines | Summary of Changes |
| :--- | ---: | :--- |
| [`__init__.py`](../backend/app/research/__init__.py) | 189 | Re-exports WS3 statistical, regime, split, and L3 backtest adapter APIs alongside WS2 research primitives. |
| [data_loader.py](../backend/app/backtesting/data_loader.py) | 1,164 | Adds `_CausalBacktestAdjustmentCache` and `_get_adjusted_df_view` (`PointInTimeMarketView.get_adjusted_ohlcv` preserves `.copy()` isolation). |
| [engine.py](../backend/app/backtesting/engine.py) | 600 | Instantiates run-level `_CausalBacktestAdjustmentCache` once per `BacktestEngine.run()` and passes it to `PointInTimeMarketView`. |
| [strategies.py](../backend/app/backtesting/strategies.py) | 858 | Appends `FactorQuintileStrategy(BacktestStrategy)` with `T+1` two-step `SELL -> settle -> BUY` rebalancing (`ALLOWED_STRATEGIES` untouched). |
| [batches.py](../backend/app/data/ingestion/batches.py), [fundamentals.py](../backend/app/research/fundamentals.py), [factors.py](../backend/app/research/factors.py), [panel.py](../backend/app/research/panel.py), [test_stage14_ws2_research.py](../tests/test_stage14_ws2_research.py) | — | WS2 Section 5.3 Low (#1–#5) and Informational (#1–#3) remediations plus regression assertions (`23` total WS2 tests). |

---

## 4. Quantitative Validation & Empirical Results (`L1_TECHNICAL`, Synthetic `N=36, T=1,008`)

> **Epistemic Boundary:** Every run below executes against synthetic prices, corporate actions, and fundamentals (`SYNTH_NIFTY_36`, `is_synthetic=True`, capped at `L1_TECHNICAL`). Metrics prove pipeline, statistical-estimator, and accounting correctness — **never** genuine Indian-market alpha or profitability.

### 4.1 Positive Semi-Definite Bartlett HAC & Monte Carlo Type-I Calibration
- `compute_bartlett_hac_mean_test` uses `1/T` Fejér weighting with bandwidth $q = \min(\lfloor T/3 \rfloor, \max(2h, (h - 1) + \lfloor 4 (T/100)^{2/9} \rfloor))$, grid-anchored gaps (no interpolation, failing closed to `UNDERPOWERED` if missing fraction `> 10%`, `T_indep < 12`, or `T / q < 5`), `VIF`, `t_eff`, and `df = max(2, t_eff - 1)`.
- Counterexample check on $u = [-0.155, 0.725, 0.697, -1.503, -0.344, 0.431, 0.857, 1.344, -1.939, -0.113]$ ($q=4$) confirms $1/(T-j)$ produces negative variance (`-0.05916`) whereas $1/T$ remains positive (`+0.16367`).

**Observed Multi-Process Monte Carlo Calibration (`run_bartlett_hac_monte_carlo_calibration`, `T=1,008, h=20, 300 replications, seed=2026, alpha=0.05`):**

| DGP Scenario | Naive $t$ Type-I Rate | Bartlett HAC Type-I Rate | Non-Overlapping Type-I Rate | Conservative $p_{\text{cons}}$ Type-I Rate |
| :--- | :---: | :---: | :---: | :---: |
| `iid` (white noise) | `0.053` | `0.073` | `0.023` | `0.003` |
| `ma_h_minus_1` (overlapping $h=20$) | `0.623` | `0.067` | `0.040` | `0.037` |
| `ar1_05_plus_ma` ($\rho=0.5$ + MA(19)) | `0.657` | `0.063` | `0.047` | `0.047` |
| `ma_with_8pct_gaps` (non-interpolated grid) | `0.657` | `0.093` | `0.053` | `0.050` |

### 4.2 Tier A Cross-Section Inference, Multi-Horizon Decay & Multiple Testing (`SYNTH_NIFTY_36`, `sessions[320..880]`, `h=20`)
- All IC evaluation prefers `neutralized_ranks` when neutralization is active (`else uniform_ranks`), annualizes ICIR strictly from non-overlapping $h$-step series via $\sqrt{252/h}$, segregates baseline observed returns from the `-1.0` unresolved-delisting stress ledger, and evaluates `p_cons = max(p_nonov, p_hac_2h)`.
- **Observed Tier A (`M_TierA = 5` Holm-Bonferroni on synthetic fixture):** `mom_12_1` (`mean_ic=0.0056`, `VIF=12.73`, `t_eff=44.1`, `p_cons=0.9035`, `Holm=1.0`), `val_ep_ttm` (`mean_ic=-0.0036`, `p_cons=0.8697`, `Holm=1.0`), `qual_roe_ttm` (`mean_ic=-0.0137`, `p_cons=0.5476`, `Holm=1.0`), `low_vol_60d` (`mean_ic=0.0770`, `VIF=22.62`, `t_eff=24.8`, `p_hac2h=0.0915`, `p_nonov=0.1368`, `p_cons=0.1368`, `Holm=0.6842`), `rev_5d` (`mean_ic=0.0092`, `p_cons=0.6971`, `Holm=1.0`) -> `0/5` rejected cleanly.
- **Observed `mom_12_1` IC Decay Curve (`SYNTH_NIFTY_36`):** `h=5` (`OK`, `mean_ic=0.0032`, `p_cons=0.8218`), `h=20` (`OK`, `mean_ic=0.0056`, `p_cons=0.9035`), `h=40` (`OK`, `mean_ic=0.0191`, `p_cons=0.7081`); over `561` sessions, `h=60` correctly trips the power guard (`T_indep=10 < 12`, `T/q=4.68 < 5.0` -> `status="UNDERPOWERED"`).
- **Exact DSR Verification:** `expected_max_standard_normal_order_stat(1) = 0.0`, `Z_0(50) = 2.276303`, textbook `SR_ann=1.50, T=1260, M=50` reproduces `DSR = 0.8586`, variance lower bound enforces `>= 1/(n_eff - 1)`, and `TrialCounterLedger` preserves failed/underpowered trials across `M_family` and `M_global`.

### 4.3 Jegadeesh–Titman `K`-Tranche Simulator & Causal Continuous Regime HAC
- **`mom_12_1` JT Tranches (`h=20`, `india_delivery_configurable_v1` `16.12 bps` one-way assumed cost):**
  - `rebalance=20` (`K=1`, `28` steps): `mean_one_way_turnover_q5 = 0.2832`, `to_q1 = 0.2440`, breakeven L/S cost `= 66.3 bps`.
  - `rebalance=5` (`K=4`, `112` steps): `mean_one_way_turnover_q5 = 0.0699` (**4.05x turnover dampening**), `to_q1 = 0.0558`, breakeven L/S cost `= 50.1 bps`.
- **Causal Market Regimes & Score HAC (`label_causal_market_regimes`, `evaluate_regime_dummy_hac`):**
  - `q=40`, `matrix_min_eigenvalue = 1.051e-4 >= 0`, `status = OK`, conservative `df_effective = 10.0`.
  - `BEAR_HIGH_VOL` (`n=202, t_indep=15, df=14.0, p=0.4871`), `BEAR_LOW_VOL` (`n=113, t_indep=11, df=10.0, p=0.5697`), `BULL_LOW_VOL` (`n=238, t_indep=14, df=13.0, p=0.8119`), while rare `BULL_HIGH_VOL` (`n=8, t_indep=1 < 3`) accurately sets `status="SUPPRESSED_LOW_REGIME_N"` (`p_value_hac=None`).

### 4.4 Level 3 `BacktestEngine` Integration & `_CausalBacktestAdjustmentCache`
- **Cache Exactness & Speedup:** `_CausalBacktestAdjustmentCache` matches `adjust_ohlcv_as_of` bit-for-bit (`pandas.testing.assert_frame_equal(..., check_exact=True)` across `split_bonus_only` and `total_return`), cutting per-call adjustment latency from `19.757 ms/call` to `3.426 ms/call` (**5.77x per-call speedup**; full Stage 1.3 suite runtime improved from `22.79s` to `12.27s`).
- **Dual Level 3 Run (`mom_12_1`, `iids=1..30`, `sessions[320..860]`, `rebalance=20`, `volume_impact` slippage, `5%` ADV participation cap, `ADV_20 >= 10,000`, `T+1` two-step settlement):**
  - **`L3a` (`INR 10,00,000`, `enforce_risk_gates=False`):** `final_value = INR 549,739.79`, `cagr = -0.2508`, `charges = INR 11,028.11`, `slippage = INR 6,243.40`, `0` `INSUFFICIENT_CASH` rejections, periodic `DSR` = `{m_single: 0.0005, m_family: 0.0, m_global: 0.0}`; **`EqualWeight`:** `INR 546,824.52`, `cagr = -0.2527` (`excess_cagr = +0.0019`); median `1%` ADTV capacity estimate `= INR 12,55,911`.
  - **`L3b` (`INR 5,000`, `enforce_risk_gates=True`):** Baseline (`DP=0`): `INR 4,593.77`, `charges = INR 6.05`, `physical_executability_pct = 3.57%`; DP stress (`INR 15.93 + 18% GST`): `INR 4,481.00`, `charges = INR 118.83`, `dp_drag_pct = 2.26%`.
  - **Full `SYNTH_NIFTY_36` Safeguard:** Cleanly quarantines `(35, 36)` (`RIGHTS`/`MERGER`) while `EqualWeight` fails closed with `UNRESOLVED_DELISTING` on held `SYN14_33` rather than fabricating recovery prices.
  - All Level 3 and JT outputs attach `COST_ASSUMPTION_NOTICE` (`is_verified_exchange_tariff=False`) and `PRI_VS_TRI_NOTE`.

---

## 5. Verification, Scope Isolation & Open Non-Blocking Findings

### Executed Verification Commands (Post-Final-Edit)
1. **Lint (`ruff check`):**  
   `.\.venv\Scripts\python.exe -m ruff check backend/app/research backend/app/backtesting/data_loader.py backend/app/backtesting/engine.py backend/app/backtesting/strategies.py backend/app/data/ingestion/batches.py tests/test_stage14_ws2_research.py tests/test_stage14_ws3_stats_and_l3.py`  
   -> **`All checks passed!`** (exit `0`).
2. **Type Check (`mypy`):**  
   `.\.venv\Scripts\python.exe -m mypy --explicit-package-bases backend/app/research backend/app/backtesting/data_loader.py backend/app/backtesting/engine.py backend/app/backtesting/strategies.py backend/app/data/ingestion/batches.py`  
   -> **`Success: no issues found in 16 source files`** (exit `0`).
3. **Bytecode Compilation (`compileall`):**  
   `.\.venv\Scripts\python.exe -m compileall -q backend ml tests` -> exit `0`.
4. **Full Repository Pytest Suite:**  
   `.\.venv\Scripts\python.exe -m pytest tests/ -q`  
   -> **`248 passed in 482.43s (0:08:02)`** (`0` failed, `0` skipped — covering Stages 0.1–1.3 `174`, WS2 `23`, WS3 `11`, and technical/fundamental/ML/risk units `40`).
5. **Alembic & PostgreSQL Read-Only Verification:**  
   - `.\.venv\Scripts\alembic -c backend/alembic.ini check` -> **`No new upgrade operations detected.`** (`33c8a72e4933 (head)`).
   - `SET TRANSACTION READ ONLY` across `stockpile_db` and `stockpile_test_db` -> **`rev=33c8a72e4933`, `tables=29`, `non_empty={}`** on both DBs.
6. **Independent Read-Only Audits:**
   - `quant-researcher` (`8cba916f-00b1-4180-af28-4d9a826246ff`): **`GO`** (`1 passed` WS2 remediation check + `5 passed` targeted WS3 checks + `-B -c` JT/DSR/`return_resid` probes; `0 Critical / 0 High / 0 Medium / 0 Low`).
   - `qa-security-engineer` (`f7e1f7e0-58e2-4b9b-8f05-ff2bbf5c1178`): **`GO`** (`ruff`, `mypy`, `alembic check`, read-only DB zero-row verification, `40 passed, 1 deselected` non-DB Stage 1.3 suite, `7 passed` Stage 1.3 API/E2E tests, and edge-case security probes; `0 Critical / 0 High / 0 Medium`).

### Open Non-Blocking Low & Informational Items (Logged for Optional WS4 Housekeeping)
1. **Low ([`panel.py:277-284`](../backend/app/research/panel.py#L277-L284)) — `_CausalCleanSliceCache` empty-before-action edge:** When a `RIGHTS`/`MERGER` occurs while `raw_df` has `0` bars (`n_cur == 0`) and bars start arriving later, incremental append retains `latest_unsupported_ex_date=None` instead of forcing `need_recompute = True` (`or (n_cur == 0 and end_pos > start_pos)`). Zero price-adjustment corruption and zero look-ahead leakage; only missingness metadata (`INSUFFICIENT_HISTORY` vs `UNSUPPORTED_ACCOUNTING`) is affected.
2. **Informational ([`stats.py:878-884`](../backend/app/research/stats.py#L878-L884)):** Closed lower bound `t_start <= meta_i.delisted_date <= t_end` in JT `INELIGIBLE_ENTRY` stress touches boundary rebalance dates symmetrically across adjacent windows.
3. **Informational ([`regimes.py:333-373, 426-447`](../backend/app/research/regimes.py#L333-L447)):** `RegimeHACAnalysisResult` keeps finite per-regime `p_value_hac` when `t_indep_r >= 3` even if overall `status == "UNDERPOWERED"`; callers must check `result.status == "OK"` first.
4. **Informational ([`backtest_adapter.py:340-348`](../backend/app/research/backtest_adapter.py#L340-L348)):** `l3b_physical_executability_pct` does not explicitly guard `res_l3b_base.status == RunStatus.COMPLETED` when computing fill rate from order events.
5. **Informational ([`docs/PHASE1_STAGE_1_4_WORKSTREAM_1_REPORT.md`](./PHASE1_STAGE_1_4_WORKSTREAM_1_REPORT.md#L175)):** Update WS1 Sec 5.1 documentation note to reflect the WS3 clarification classifying fresh-filing `<5/9` Piotroski criteria as `MISSING_SOURCE_DATA` (`1`) rather than `INSUFFICIENT_PIT_AVAILABILITY` (`7`).

---

## 6. Known Limitations & Next Decision Required from Owner

### Limitations
- **Synthetic Data Ceiling (`L1_TECHNICAL` only):** Neither PostgreSQL database holds licensed real NSE/BSE historical feeds; empirical qualification at `L2`–`L4` remains blocked pending licensed data procurement.
- **Track B Thresholds on Synthetic Fixtures:** `holdout_sessions >= 40` supports L1 fixtures in code; WS4 DB persistence must enforce the WS1 Sec 9.2 `>= 252` session minimum and cross-program date-overlap lock at the PostgreSQL layer.

### Next Decision Required
- Owner review of Workstream 3 deliverables and explicit written authorization to begin **Phase 1 Stage 1.4 Workstream 4: PostgreSQL Research Registry ORM, Alembic Migration & FastAPI Research Endpoints** (optionally including the 1-line `_CausalCleanSliceCache` `n_cur == 0` hardening above).
