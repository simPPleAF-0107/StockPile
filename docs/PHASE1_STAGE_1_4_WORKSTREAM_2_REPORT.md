# StockPile — Phase 1 Stage 1.4 Workstream 2 Completion Report
## PIT Panel, Shared Data Loader & Factor Engine (`L1_TECHNICAL`)

- **Stage / Workstream:** Phase 1 Stage 1.4 — Workstream 2 *(strictly bounded; Workstream 3 not started)*
- **Verification Status:** **`COMPLETE — GO / APPROVED`**
- **Epistemic Cap:** **`L1_TECHNICAL` ONLY** *(all panel runs executed exclusively against deterministic `is_synthetic=True` fixtures; canonical DBs remain empty)*
- **Independent Audit Verdicts:**
  - `quant-researcher`: **`GO / APPROVED`** (`0 Critical · 0 High · 0 Medium · 3 non-blocking Low · 3 Informational`)
  - `qa-security-engineer`: **`GO / APPROVED`** (`0 Critical · 0 High · 0 Medium · 4 non-blocking Low · 2 Informational`)

---

## 1. Executive Summary

Workstream 2 delivers the deterministic point-in-time (PIT) quantitative data preparation, corporate-action clean-slicing, single-track SEBI LODR fundamental aggregation, causal forward-return, 22-field factor registry, cross-sectional preprocessing, and `N >= 36, T >= 1,008` Level-1 synthetic validation pipeline under `backend/app/research/` alongside hardened Stage 1.1 ingestion guarantees and additive `data_loader.py` extensions.

Key verified outcomes:
- **Zero Look-Ahead & Zero DB Leakage:** Future-truncation canary tests and direct `0.000e+00` cache/beta parity checks prove that signals at date $t$ are bit-identical whether computed sequentially across 1,008 sessions or cold-started on truncated history $\le t$.
- **Zero Premature WS3/WS4 Leakage:** No HAC estimators, BY/Holm multiple-testing families, Deflated Sharpe Ratios, regime-dummy regressions, Jegadeesh–Titman $K$-tranches, ORM tables, Alembic migrations, or FastAPI routes exist in WS2.
- **Full Regression & Static Integrity:** **`236/236`** backend tests passed (`22/22` in [test_stage14_ws2_research.py](../tests/test_stage14_ws2_research.py)), Ruff (`0` errors across all WS2 files), Mypy (`0` issues across `97` source files), `python -m compileall` (`exit 0`), `alembic check` (`No new upgrade operations detected`), and read-only PostgreSQL verification (`stockpile_db` & `stockpile_test_db` both at `33c8a72e4933` with `0` rows across `29` domain tables) all passed cleanly.

---

## 2. Ratified Owner Decisions Compliance Matrix

| Decision | Ratified Requirement | WS2 Implementation & Evidence |
| :--- | :--- | :--- |
| **1. Future API Model** | Bounded sync `201` for WS4 L1; separate L3 endpoint; NO `asyncio.create_task` workers | Deferred to WS4; no background worker systems or API endpoints created in WS2. Fast vectorized NumPy slice cache achieves `~24s` per full `36 × 541` eval panel (3 full runs in `73.46s`). |
| **2. Unresolved Delistings** | Excluded from baseline observed returns (`None`) + explicit counts + pre-halt exposure + separate `-100%` stress ledger | [forward_returns.py](../backend/app/research/forward_returns.py) emits `UNRESOLVED_DELISTING` (`return_tot=None`, `stress_minus_100_return=-1.0`, `pre_halt_exposure_px`), aggregated in `DelistingExposureSummary` & `stress_minus_100_returns` inside [panel.py](../backend/app/research/panel.py). |
| **3. Normalized INR Units** | Reject Lakhs/Crores/foreign monetary units without silent scaling | Enforced at CSV ingestion (`_NON_INR_HEADER_HINT_RE`, [batches.py](../backend/app/data/ingestion/batches.py)), `validate_inr_monetary_unit` ([fundamental_loader.py](../backend/app/data/ingestion/fundamental_loader.py)), and runtime `require_explicit_inr_unit` ([fundamentals.py](../backend/app/research/fundamentals.py)). |
| **4. Book Equity Fallback** | `total_equity` else `total_assets - total_liabilities` on same INR filing & consolidation track; NEVER `book_value * shares_outstanding` | `_book_equity_from_filing` ([fundamentals.py](../backend/app/research/fundamentals.py#L238-L250)) strictly computes `total_equity` else `total_assets - total_liabilities`; regression-tested banning `book_value * shares_outstanding`. |
| **5. No `DELETE` Operations** | Unsupported `DELETE -> 405`; audit log service deletion attempts | Deferred to WS4 API/service layer; no deletion endpoints or DB mutations added in WS2. |
| **6. Level-1 Data Cap** | `L1_TECHNICAL` only via deterministic `N >= 36, T >= 756–1,008` synthetic fixtures; no empirical alpha claims | `PITPanel` sets `epistemic_cap="L1_TECHNICAL"`, `is_synthetic=True`, `is_official_feed=False`, and emits `SYNTHETIC_RESEARCH_DATA` + `PRI_VS_TRI_NOTE` warnings; canonical fixture provides `N=36`, `T=1,008` sessions (`2019-01-02 -> 2022-11-16`). |

---

## 3. Deliverable File Inventory

### Modified Existing Modules (Strictly Permitted Files Only)

| File | Lines | Scope of Changes |
| :--- | :---: | :--- |
| [universe.py](../backend/app/data/ingestion/universe.py) | 391 | Added `assert_matching_row_provenance` (`is_synthetic`, `source`, optional `provenance_tier`/`is_official_feed`); enforced it on `ingest_index_constituents` duplicate skips. |
| [price_loader.py](../backend/app/data/ingestion/price_loader.py) | 423 | Resolved effective provenance flags and enforced `assert_matching_row_provenance` on `ingest_ohlcv` duplicate date skips. |
| [index_loader.py](../backend/app/data/ingestion/index_loader.py) | 251 | Enforced `assert_matching_row_provenance` on `ingest_index_ohlcv` duplicate date skips. |
| [fundamental_loader.py](../backend/app/data/ingestion/fundamental_loader.py) | 470 | Added `validate_inr_monetary_unit`, `assert_matching_row_provenance` on duplicate revision skips, precomputed `observed_sessions` lookup, and pre-grid `pub_date < ordered[0]` preservation in `_resolve_pub_date_precomputed`. |
| [batches.py](../backend/app/data/ingestion/batches.py) | 623 | Added `_scrub_sensitive_text` (DSNs, all `http/https` URLs, `\` & `/` Windows/UNC/UNIX paths, sensitive files, Bearer/JWTs, prefixed/inline secret key values), `_NON_INR_HEADER_HINT_RE` CSV unit header rejection, and batch provenance validation. |
| [data_loader.py](../backend/app/backtesting/data_loader.py) | 949 | Additive `MAX_UNIVERSE_INSTRUMENTS = 500`, `BarLiquidityRecord`, `ResearchDatasetBundle`, 27+5 `Fundamental` field extraction, `load_research_dataset_bundle_from_db`, preserving `load_historical_dataset_from_db` unchanged. |

### Created `backend/app/research/` Modules & Test Suite

| File | Lines | Purpose |
| :--- | :---: | :--- |
| [\_\_init\_\_.py](../backend/app/research/__init__.py) | 94 | Public WS2 package exports (`FACTOR_REGISTRY`, `PITPanelBuilder`, etc.). |
| [specs.py](../backend/app/research/specs.py) | 750 | 22-field immutable `FactorSpec`, 7-code `MissingReason` & `MISSING_REASON_PRECEDENCE`, SHA-256 spec hash, `21` static specs (`5` Tier-A primaries), static `get_factor_spec` rejecting dynamic expressions/`eval()`. |
| [corporate_actions.py](../backend/app/research/corporate_actions.py) | 221 | `CleanCASliceResult`, `adjust_ohlcv_clean_slice_as_of` slicing strictly post-`RIGHTS`/`MERGER`, quarantining overlapping lookback/forward windows, guarding first-bar same-day dividends, safe `datetime` handling. |
| [fundamentals.py](../backend/app/research/fundamentals.py) | 717 | `PITFundamentalSnapshot`, single-track isolation, INR-only validation, `Q4 = FY - (Q1+Q2+Q3)` synthesis + multi-year restatement drift safeguard, semi-annual `Q2` rolling OCF/FCF, `BookEquity_PIT`, Piotroski `>= 5` criteria, PIT-exclusion flags. |
| [forward_returns.py](../backend/app/research/forward_returns.py) | 589 | `ForwardReturnObservation`, `open[t+1] -> open[t+h+1]` / `close[t+h]`, chronological split-before-dividend & same-day pre-split accrual, `FORCED_DELISTING` vs `max_exit_wait=10` suspension rollover vs `UNRESOLVED_DELISTING` (`>5` halted/missing sessions) + `-1.0` stress scenario, causal `[t-251, t]` beta & `R_resid`. |
| [factors.py](../backend/app/research/factors.py) | 1,001 | `CleanSeriesBuffers`, `O(1)` `active_cumsum` active-bar counter, `evaluate_upstream_liquidity_gate` (raw-tail fallback post-`RIGHTS`/`MERGER`), `compute_atomic_factor_for_instrument` enforcing strict `4 -> 5 -> 6 -> 7 -> 1 -> 2 -> 3` precedence, simple-return & log-return rejection. |
| [processor.py](../backend/app/research/processor.py) | 339 | `ProcessedCrossSectionDate`, `process_cross_section_date` (`ZERO_VARIANCE`, breadth `<20`/`<25`, MAD clipping before neutralization, uniform `(0, 1)` rank & z-score, `sector_if_ge5` + `"OTHER"` pooling, `sector_and_size_ols`, tie-safe quintiles, pure non-mutation). |
| [panel.py](../backend/app/research/panel.py) | 1,132 | `PITPanelConfig`, `PITPanel`, `PITPanelBuilder` executing the 12-step chronological pipeline, `_CausalCleanSliceCache` (capacity-doubling read-only NumPy views), O(1) incremental fundamental aging, vectorized rolling beta, OLS 5-session MCap gate, deterministic SHA-256 hash. |
| [\_\_init\_\_.py](../tests/fixtures/__init__.py) | 1 | Test fixture package marker. |
| [stage14_synthetic_fixture.py](../tests/fixtures/stage14_synthetic_fixture.py) | 657 | Deterministic `N=36`, `T=1,008` L1 generator (`planted_alpha` & `pure_noise` modes) exercising Financial Services, splits, same-day split+dividend, bonus, `RIGHTS`, `0.0` FCF/dividend, negative `TE`, index transitions, forced/unresolved delistings, and PIT filings. |
| [test_stage14_ws2_research.py](../tests/test_stage14_ws2_research.py) | 1,136 | 22-test comprehensive unit, causality, provenance, precedence, caching, and full L1 pipeline suite (purely in-memory doubles; zero PostgreSQL mutations). |

---

## 4. Technical Architecture & Verified Financial Invariants

### 4.1 Hardened Stage 1.1 Ingestion & Additive Data Loader
- **Duplicate-Skip Provenance Integrity:** `execute_idempotent_batch`, `ingest_ohlcv`, `ingest_index_ohlcv`, `ingest_index_constituents`, and `ingest_fundamentals` all enforce matching `(is_synthetic, source, provenance_tier, is_official_feed)` before skipping duplicate keys, raising explicit `ValueError("Provenance conflict ...")` on mismatch.
- **INR-Only & Secret Scrubbing:** `ingest_fundamentals_csv_batch` rejects non-INR headers (`_crores`, `_cr`, `_lakhs`, `(cr)`, `(lakhs)`, `(in cr)`, `[cr]`, `_usd`, etc.) and unit values without rescaling; `sanitize_batch_metadata` redacts banned keys and scrubs embedded DSNs, URLs, Windows (`\` and `/`) / UNC / Unix paths, key filenames, Bearer tokens, JWTs, and unquoted key-value secrets.
- **Bounded Research Loader:** [data_loader.py](../backend/app/backtesting/data_loader.py) enforces `len(instruments) <= 500` across `explicit_instruments`, `index_constituents`, and `all_eligible`, preserves `turnover_inr`, `deliverable_pct`, and `vix_bars` (`INDIA_VIX`), and reads zero rows from deprecated `DailyReturn`, `QuarterlyResult`, or mutable `Instrument.active`.

### 4.2 Factor Registry (`22` Fields) & Strict Simple-Return Semantics
- `FACTOR_SPEC_FIELD_COUNT == 22` across `21` registered specs in `FACTOR_REGISTRY`.
- Strictly `5` unique Tier-A primary hypotheses (`is_tier_a_primary=True`): `mom_12_1` (`MOMENTUM`), `val_ep_ttm` (`VALUE`), `qual_roe_ttm` (`QUALITY`), `low_vol_60d` (`LOW_VOL`), and `rev_1m` (`REVERSAL`).
- `get_factor_spec` validates strict lowercase alphanumeric/underscore patterns and rejects `eval`, `exec`, spaces, operators, and dynamic expressions; `reject_log_return_columns` / `validate_return_convention` reject non-simple return conventions.

### 4.3 Single-Track PIT Fundamentals & SEBI LODR Accounting
- Strictly uses `allow_legacy_without_published_at=False` and `< 15:30 IST` holiday/weekend next-session mapping (`effective_publication_trading_date(..., observed_sessions=...)`) with pre-grid date preservation.
- Never mixes consolidated and standalone statements in the same track; never sums raw per-share `eps`.
- Synthesizes missing `Q4 = FY - (Q1 + Q2 + Q3)` only when revisions align and revenue remains consistent; when FY restatements cause negative/inconsistent Q4 subtraction (`skipped_q4_fys`), cleanly falls back to restated `annual_fallback` even on multi-year histories.
- Half-yearly `Q2` OCF/FCF uses rolling `H1_curr + (FY_prev - Q2_prev)` within `<= 420` calendar days; genuine `0.0` FCF and `0.0` dividends are preserved (never converted to `NaN`); Financial Services issuers are excluded (`UNSUPPORTED_ACCOUNTING`) on `val_fcfp_ttm`, `qual_roce`, `qual_gp_ta`, `qual_accruals`, and `inv_asset_growth`; Piotroski requires `evaluable_criteria >= 5` via `piotroski_f_score_detailed`.

### 4.4 Causal Corporate Actions, Forward Returns & Precedence
- **Clean-Slice Pre-Slicing:** `_CausalCleanSliceCache` matches fresh `adjust_ohlcv_clean_slice_as_of` bit-for-bit (`0.000e+00` max diff across splits, bonuses, dividends, and post-`RIGHTS`/`MERGER` slices) while exposing read-only NumPy buffers (`flags.writeable == False`).
- **Dual-Date Forward Returns:** `next_open_to_next_open` (`open[t+1] -> open[t+h+1]`) and `next_open_to_close` (`open[t+1] -> close[t+h]`) accrue dividends chronologically in raw cash accounts `(t+1, tau]` (treating same-day split+dividend on pre-split basis matching `execution.py:180-186`) alongside reinvested diagnostics. Unresolved delistings (suspended/zero-vol bars or `>5`-session missing-bar gaps prior to `delisted_date`) return `return_tot=None` and log `stress_minus_100_return=-1.0`.
- **Vectorized Causal Beta:** Paired `[t-251, t]` simple-return OLS beta (`>= 120` paired obs) achieves `0.000e+00` max diff against `compute_causal_beta_as_of`, while `beta_252d` factor evaluation enforces `min_active_ratio=0.85`.
- **7-Code Missingness Precedence:** Strictly evaluates `4 (INELIGIBLE_SECURITY) -> 5 (SUSPENDED_OR_ILLIQUID) -> 6 (UNSUPPORTED_ACCOUNTING) -> 7 (INSUFFICIENT_PIT_AVAILABILITY) -> 1 (MISSING_SOURCE_DATA) -> 2 (INSUFFICIENT_HISTORY) -> 3 (INVALID_DENOMINATOR)` with `resolve_highest_precedence_reason`.

---

## 5. Verification, Scope Isolation & Audit Evidence

### 5.1 Executed Verification Commands (Post-Final-Edit)

| Check / Command | Scope | Result |
| :--- | :--- | :--- |
| `.venv\Scripts\python.exe -m pytest tests/test_stage14_ws2_research.py -v` | Dedicated Stage 1.4 WS2 suite | **`22 passed in 71.16s–81.48s`** (`0` failed, `0` skipped) |
| `.venv\Scripts\python.exe -m pytest tests/ -q -ra` | Full backend regression (`Stage 0.1–1.4 WS2`) | **`236 passed in 93.47s–139.42s`** (`0` failed, `0` skipped) |
| `.venv\Scripts\ruff.exe check backend/app/research backend/app/backtesting/data_loader.py backend/app/data/ingestion/*.py tests/fixtures tests/test_stage14_ws2_research.py` | Lint & import hygiene on WS2 targets | **`All checks passed!`** (`0` errors) |
| `.venv\Scripts\mypy.exe --explicit-package-bases backend/app` | Strict static type checking | **`Success: no issues found in 97 source files`** (`0` errors) |
| `.venv\Scripts\python.exe -m compileall -q backend ml tests` | Bytecode compilation across full repo | **`exit 0`** |
| `.venv\Scripts\alembic.exe -c backend/alembic.ini check` | ORM vs schema parity | **`No new upgrade operations detected.`** (`exit 0`) |
| Read-only SQLAlchemy inspection (`SET TRANSACTION READ ONLY`) | Both canonical PostgreSQL DBs | `stockpile_db`: `rev=33c8a72e4933`, `29` domain tables, **`0` rows**; `stockpile_test_db`: `rev=33c8a72e4933`, `29` domain tables, **`0` rows** |

### 5.2 Scope Isolation Verification
- `ml/features/feature_builder.py`, `backend/app/backtesting/engine.py`, `backend/app/database/models/*`, `backend/migrations/*`, `backend/app/api/*`, `frontend/*`, and `backend/app/config.py` (`TRADING_MODE=PAPER`, `analysis_allow_provider_fallback=False`) remain completely unmodified by WS2 (verified via filesystem timestamps and codebase search).

### 5.3 Independent Audit Findings & Open Non-Blocking Low Items
Both independent specialist auditors resolved initial findings (`2` High, `7` Medium pre-remediation) to **`0 Critical · 0 High · 0 Medium`** and issued final **`GO / APPROVED`** verdicts (`quant-researcher` `99676a76...`, `qa-security-engineer` `10eaf961...`).

Non-blocking **Low** and **Informational** items logged cleanly for optional early-WS3 housekeeping (none affect `236/236` correctness or causality):
1. **Low (`factors.py:555-558`):** Inside `_check_fund_component_readiness`, `prior_year_values` (`INSUFFICIENT_HISTORY` 2) is checked ahead of `required_values` (`MISSING_SOURCE_DATA` 1) when both current-year fields and prior-year fields are missing on the same visible filing; also iterating `ages` exits on the first `None` before checking later `ages` for `> max_age` (`7`).
2. **Low (`panel.py:973-977`):** For `beta_252d` (`lookback_sessions=252` vs `min_history_bars=121`), `_wrap_quarantine` inspects `min_history_bars - 1` (`120` sessions) while `beta_by_iid` invalidates across `252` sessions, classifying a `RIGHTS`/`MERGER` strictly in `[t-252, t-121]` as `MISSING_SOURCE_DATA` instead of `UNSUPPORTED_ACCOUNTING` (output value remains safely `None`).
3. **Low (`fundamentals.py:448-454`):** If an earlier FY resides in `skipped_q4_fys` (e.g. `2021`) while all four explicit quarters of the *next* fiscal year (`2022 Q1..Q4`, no `2022` annual yet) become available, `latest_annual_fy in skipped_q4_fys` keeps selecting `FY2021` `annual_fallback` until `FY2022` annual arrives.
4. **Low (`factors.py:961, 971-972`):** Minor `qual_piotroski` edge classifications (`<5/9` evaluable criteria on fresh filings returns `INSUFFICIENT_PIT_AVAILABILITY` per WS1 Sec 5.1 L175; latest FY visible + prior FY `NULL published_at` returns `INSUFFICIENT_HISTORY`).
5. **Low (`batches.py:79`):** `_SECRET_VALUE_RE` does not redact quoted inline strings (`secret_key="QUOTED_SECRET"` or JSON fragments inside free text), mitigated in `sanitize_batch_metadata` by dictionary key stripping (`_FORBIDDEN_META_TOKENS`).
6. **Informational:** `_NON_INR_HEADER_HINT_RE` catches `lac`/`lakh`/`lakhs`/`cr`/`crore`/`crores` but not informal `lacs`/`crs` plural spellings; `_compute_panel_reproducibility_hash` hashes full output factor vectors and forward returns cleanly while omitting `max_fundamental_age_override`, `min_adv_20`, `min_adtv_20_inr`, and `require_explicit_inr_unit` from its config summary header; `evaluate_upstream_liquidity_gate`'s `bar_t` lookup assumes `raw_bars_by_date` respects caller synthetic filtering (`PITPanelBuilder` enforces `include_synthetic` upstream).

---

## 6. Known Limitations & Explicit Next Owner Decision

### Known Limitations
1. **No Real Market Dataset Loaded (`L1_TECHNICAL` Only):** PostgreSQL databases hold `0` historical rows; WS2 establishes mathematical, PIT, accounting, and pipeline validity strictly on deterministic synthetic fixtures (`N=36`, `T=1,008`) — never live Indian equity alpha.
2. **Compute Scaling Ahead of WS4 HTTP (`500 × 2,520`):** Current panel throughput (`~24s` per `36 × 541` panel) meets synthetic L1 development needs; WS3 should further vectorize inner per-factor/forward-return loops ahead of WS4's synchronous `30s` `500 × 2,520` HTTP boundary.

### Next Decision Required from Owner
- **Explicit Authorization Requested:** Authorize **Phase 1 Stage 1.4 — Workstream 3 (Statistical Validation & Level 3 `BacktestEngine` Adapter)** per [PHASE1_STAGE_1_4_WORKSTREAM_1_REPORT.md](./PHASE1_STAGE_1_4_WORKSTREAM_1_REPORT.md), covering pure-NumPy $1/T$ PSD Bartlett HAC (`q = min(floor(T/3), max(2h, h-1+auto))`), Monte Carlo Type I calibration checks (`<= 0.05`), `nonov` IC & $\sqrt{252/h}$ ICIR, Jegadeesh–Titman $K$-tranches, `BY`/`Holm`/`DSR`, continuous regime-dummy OLS, `Track A/B` purged splits, causal `_adj_cache` speedup, `FactorQuintileStrategy`, and resolving the non-blocking WS2 Low housekeeping items cleanly before WS4 migration.
