# StockPile — Phase 1 Roadmap: Quantitative Research & Intelligence

**Status:** Proposed Architecture & Implementation Plan *(Planning Only — Implementation Not Authorized)*  
**Baseline:** Phase 0 Complete (`Stages 0.1–0.7`, independent QA `APPROVED`, Alembic `2503e1eb9769 (head)`, `TRADING_MODE=PAPER`, `INR 5,000` default paper capital, `analysis_allow_provider_fallback=False`)  
**Canonical Constraints:** [AGENTS.md](file:///d:/Projects/StockPile/AGENTS.md), [PROJECT_STATE.md](file:///d:/Projects/StockPile/docs/PROJECT_STATE.md), [ARCHITECTURE.md](file:///d:/Projects/StockPile/docs/ARCHITECTURE.md), [DECISIONS.md](file:///d:/Projects/StockPile/docs/DECISIONS.md), [FINANCIAL_METHODOLOGY.md](file:///d:/Projects/StockPile/docs/FINANCIAL_METHODOLOGY.md), [RISK_POLICY.md](file:///d:/Projects/StockPile/docs/RISK_POLICY.md)

---

## 1. Phase 1 Mandate & Preserved Phase 0 Invariants

Phase 1 evolves StockPile from a verified single-stock research and paper-trading shell into an evidence-driven Indian equity (NSE/BSE) quantitative research platform across eight workstreams:

1. Point-in-time historical market-data architecture & provider governance
2. Point-in-time fundamental filing lineage & corporate-action normalization
3. Leakage-free backtesting engine & realistic Indian execution simulation
4. Multi-stock quantitative factor research & statistical validation
5. Causal market-regime detection & weight-adaptation ablation
6. Leakage-safe multi-stock ML research, calibration gates, SHAP & registry promotion
7. Constrained portfolio optimization & risk intelligence
8. Research explainability, grounded AI assistant & frontend research workbench

Every Phase 0 safety invariant remains strictly binding throughout Phase 1:
- **Execution Safety:** `TRADING_MODE=PAPER` remains hard-enforced (`LIVE` raises `ValidationError`); leverage, derivatives, and short selling remain disabled; any optimizer or research output only proposes `PENDING` [TradeProposal](file:///d:/Projects/StockPile/backend/app/database/models/trading.py) records gated by human approval and live [RiskEngine](file:///d:/Projects/StockPile/backend/app/engines/risk/engine.py) revalidation.
- **No Fabricated Live Evidence:** No market-data provider is enabled by assumption. Until licensed feeds are evaluated, approved, and configured, all research/test datasets carry explicit provenance (`source`, `retrieved_at`, `is_synthetic=True`, `is_official_feed=False`) and UI banners prohibiting interpretation as real-world performance.
- **Zero Look-Ahead / Zero Leakage:** Every research signal, factor rank, corporate action adjustment, fundamental ratio, market regime classification, ML feature/scaler/calibration, and portfolio covariance estimate computed for session $t$ must strictly consume information known on or before market close / effective IST date $t$.

---

## 2. Current-State Gap Baseline (Verified From Existing Codebase)

Phase 1 builds directly on working Phase 0 components while targeting verified structural gaps in existing stubs and models:

| Domain | Verified Existing Baseline | Structural Gap Addressed in Phase 1 |
| :--- | :--- | :--- |
| Instruments & History | [instrument.py](file:///d:/Projects/StockPile/backend/app/database/models/instrument.py), [market_data.py](file:///d:/Projects/StockPile/backend/app/database/models/market_data.py), [price_loader.py](file:///d:/Projects/StockPile/backend/app/data/ingestion/price_loader.py) | `Instrument` only has boolean `active` (no `listed_date`, `delisted_date`, `listing_status`, or historical index/universe membership intervals -> survivorship bias risk); no `corporate_actions` table; `MarketPrice.adjusted_close` lacks point-in-time split/bonus factor lineage; [NSEDataProvider](file:///d:/Projects/StockPile/backend/app/data/providers/nse.py) price/index methods are empty stubs |
| Fundamentals | [fundamental.py](file:///d:/Projects/StockPile/backend/app/database/models/fundamental.py), [validators.py](file:///d:/Projects/StockPile/backend/app/data/validation/validators.py) | `ix_fundamentals_instrument_period` enforces 1 row per `(instrument_id, fiscal_year, fiscal_quarter)` so restatements overwrite original filings; lacks canonical balance-sheet/CF fields (`total_assets`, `current_assets`, `current_liabilities`, `long_term_debt`, `total_liabilities`, `retained_earnings`, `operating_cash_flow`, `gross_profit`, `shares_outstanding`); `QuarterlyResult` not exported in [models/\_\_init\_\_.py](file:///d:/Projects/StockPile/backend/app/database/models/__init__.py) |
| Normalization | [normalization/\_\_init\_\_.py](file:///d:/Projects/StockPile/backend/app/data/normalization/__init__.py) | Empty stub package; no deterministic split/bonus price/volume/share adjustment engine |
| Backtesting | [backtesting/\_\_init\_\_.py](file:///d:/Projects/StockPile/backend/app/backtesting/__init__.py), [backtest.py](file:///d:/Projects/StockPile/backend/app/database/models/backtest.py), [BacktestMetrics](file:///d:/Projects/StockPile/backend/app/portfolio/manager.py#L512-L594), [endpoints.py](file:///d:/Projects/StockPile/backend/app/api/endpoints.py#L547-L572) | `backtesting/` is an empty package; `/api/v1/backtests/` returns placeholder JSON without DB persistence; `BacktestRun` lacks `user_id` (ownership/IDOR risk), run lifecycle `status`, provenance (`is_synthetic`, `dataset_source`), and curve points; `BacktestMetrics` diverges from [RiskEngine](file:///d:/Projects/StockPile/backend/app/engines/risk/engine.py) (`ddof=0` Sharpe, conditional `excess < 0` Sortino instead of full-sample LPM2, unaligned CAGR spread `alpha`) |
| Quant & Regime | [factors.py](file:///d:/Projects/StockPile/backend/app/engines/quant/factors.py) | `MultiFactorModel`, `MomentumStrategy`, `MeanReversionAnalyzer`, and single-point `MarketRegime.detect` are implemented, but historical `market_cap` is unstored (`value` FCF/MCap & `size` factors), `MarketRegime` lacks causal historical series (`detect_series`) & persistence, and `AnalysisService` does not test/wire regime-adaptive vs static weighting |
| ML Pipeline | [feature_builder.py](file:///d:/Projects/StockPile/ml/features/feature_builder.py), [trainer.py](file:///d:/Projects/StockPile/ml/training/trainer.py), [prediction.py](file:///d:/Projects/StockPile/backend/app/database/models/prediction.py), [prediction/\_\_init\_\_.py](file:///d:/Projects/StockPile/backend/app/engines/prediction/__init__.py) | Per-stock features and purged `train/val/test` trainer exist, but no PostgreSQL multi-stock panel assembler (`PanelDatasetBuilder`), no bridge from file `ml/artifacts/registry.json` to PostgreSQL `ModelRegistry`/`MLPrediction`, `engines/prediction/` is an empty stub, and runtime `ml_score` stays `None` (`shap`, `lightgbm` not in core `.venv`) |
| Optimization & AI | [manager.py](file:///d:/Projects/StockPile/backend/app/portfolio/manager.py#L246-L376), [ai/\_\_init\_\_.py](file:///d:/Projects/StockPile/backend/app/ai/__init__.py), [endpoints.py](file:///d:/Projects/StockPile/backend/app/api/endpoints.py#L575-L617) | Only single-stock `PositionSizer` exists (no multi-asset covariance / constrained weight optimizer handling `INR 5,000` whole-share discreteness); `ai/` is empty and `/assistant/query` returns canned `"ArthNex AI"` placeholder text |
| Frontend UI | [Sidebar.tsx](file:///d:/Projects/StockPile/frontend/components/layout/Sidebar.tsx), `frontend/app/*` | No UI screens for Backtesting, Factor & Regime Research, Model Registry / SHAP calibration, or Portfolio Optimization -> `TradeProposal` batches |

---

## 3. Data-Provider Architecture & Requirements (No Premature Integration)

Because no production market-data provider has been licensed or selected, Phase 1 cleanly separates **provider adapters**, **canonical staging/validation**, and **research storage**.

### 3.1 Strict Historical & Fundamental Data Requirements

| Dataset | Required Granularity & Coverage | Mandatory Fields | Point-in-Time / Bias Controls |
| :--- | :--- | :--- | :--- |
| Daily Equities OHLCV | Daily EOD bars (`>= 7`–`10` years where available for `>= 2`-year train + walk-forward + OOS windows) | `trading_date`, `open`, `high`, `low`, `close`, `volume`, optional `turnover_inr`, `deliverable_qty`, `deliverable_pct`, `upper_circuit`, `lower_circuit`, `is_suspended` | Preserve raw unadjusted exchange OHLCV; store `source`, `retrieved_at` (UTC), `is_official_feed`, `is_synthetic` |
| Universe & Listing History | All NSE/BSE listed **and delisted/suspended/merged** EQ/BE equities over the sample period | `isin` (12-char ISO 6166), exchange `symbol`, `segment`, `listed_date`, `delisted_date`, `listing_status`, index membership (`index_name`, `effective_from`, `effective_to`) | Eliminates survivorship bias in backtests, factor deciles, and ML training universes |
| Corporate Actions | All stock splits, bonus issues, rights issues, dividends, mergers, and symbol/ISIN transitions | `instrument_id`, `action_type`, `ex_date`, `record_date`, `ratio_numerator`, `ratio_denominator`, `cash_amount`, `notes`, `source`, `retrieved_at` | Adjustments computed **strictly up to evaluation date** $t$; live whole-share `PaperBroker`/backtest execution always uses raw price on $t$ with share-count/cash replay across `ex_date` |
| Benchmark & Volatility Indices | Daily EOD (`NIFTY 50`, `SENSEX`, `NIFTY 500`, `NIFTY IT`, `NIFTY BANK`, `INDIA VIX`) | `date`, `open`, `high`, `low`, `close`, `volume` (nullable), `source`, `retrieved_at` | Aligned by NSE trading sessions ([IndianMarketCalendar](file:///d:/Projects/StockPile/backend/app/core/market_calendar.py)); `VIX` staleness threshold `<= 5` calendar days |
| Point-in-Time Fundamentals & Shares | Annual (`FY`) & Quarterly (`Q1–Q4`) standalone/consolidated filings + share capital history | `period_end_date`, `published_at` (exchange filing timestamp in IST/UTC), `filing_revision`, canonical P&L/BS/CF items + `shares_outstanding` / `shareholding` | Never align by `fiscal_year` or `period_end_date` alone; effective trading date obeys post-`15:30 IST -> next session` rule (`feature_builder.py:22-28`); store `is_restated` without overwriting first-reported rows |

### 3.2 Provider Evaluation Matrix & Licensing Questions
Before adopting any vendor (e.g., official NSE/BSE bhavcopy & corporate filing archives, authorized NSE/BSE data vendors, Exchange/SEBI-compliant fundamental aggregators, or broker historical APIs), evaluation must resolve:
1. **Contractual Rights & Redistribution:** Does licensing permit PostgreSQL persistence, derived indicator/ML model training, backtest redistribution, and multi-user UI display (even in research mode)? *(Blocks unofficial scraping and `yfinance` from production promotion.)*
2. **Survivorship-Free Coverage:** Does historical bulk export include **delisted, acquired, and suspended NSE/BSE symbols**, ISIN rename mappings, and index constituent history?
3. **Publication Timestamps (`published_at`):** Are quarterly/annual financial filing release timestamps exchange-timestamped (to prevent post-quarter look-ahead)?
4. **Adjustment Transparency:** Does the feed supply unadjusted raw OHLCV separately from verified corporate-action events rather than baking opaque retroactive total-return multipliers into historical close prices?
5. **Rate Limits, SLA & Auditability:** Defined daily cutoff times (IST EOD publication), schema stability, checksums/idempotency, and total cost under budget.

### 3.3 Provider-Agnostic Ingestion Boundary
Extend [backend/app/data/providers/base.py](file:///d:/Projects/StockPile/backend/app/data/providers/base.py) with optional Phase 1 abstract/protocol interfaces (`HistoricalUniverseProvider`, `CorporateActionProvider`, `PointInTimeFundamentalProvider`) and add a **deterministic synthetic research generator adapter** (`SyntheticResearchProvider`, `is_synthetic=True`, `is_official_feed=False`, `source="synthetic_phase1_research"`) + **local verified CSV/Parquet bhavcopy & corporate-action file loader** (zero external HTTP calls when disabled!). `settings.is_external_provider_permitted` (`config.py:105-111`) continues gating all live network providers to default-off `False`.

---

## 4. Architecture & End-to-End Data Flow

```text
[Approved CSV / Local Bhavcopy / Future Licensed Provider Adapter]
   (or Explicitly Labelled SyntheticResearchProvider for Dev/Tests)
        │  (strict schema + OHLCV + ISIN + PIT published_at validators)
        ▼
[Normalization & Provenance Layer: backend/app/data/normalization/ + ingestion/]
   ├──► market_prices (raw unadjusted OHLCV) + corporate_actions (splits/bonus/dividends)
   ├──► instrument_universe_events / index_constituents (listed/delisted/constituent dates)
   ├──► market_cap_history / daily_returns + fundamentals (as-reported filing revisions)
   └──► ingestion_batches (source, is_synthetic, is_official_feed, checksum, retrieved_at)
        │
        ├──────────────────► [Backtesting Engine: backend/app/backtesting/]
        │                      • Chronological session loop (strict date <= t visibility)
        │                      • Corporate action share/cash replay + T->T+1 open fill
        │                      • Slippage + IndianTradingCosts + circuit/ADV no-fill gates
        │                      • RiskEngine/BacktestMetrics unified ledger -> BacktestRun/Trade
        │
        ├──────────────────► [Quant & Regime Engines: backend/app/engines/quant/]
        │                      • Cross-sectional MultiFactorModel + Rank IC / Quintile spreads
        │                      • Causal MarketRegime.detect_series -> market_regimes table
        │                      • Regime ablation (static vs regime-adaptive weights)
        │
        ├──────────────────► [Multi-Stock ML Research & Serving]
        │                      • Offline/Worker ml/: PanelDatasetBuilder -> 3-way purged WF splits
        │                      • Calibrated RF/XGB/LGBM -> Multi-fold OOS + SHAP + Calibration gates
        │                      • Signed manifest -> PostgreSQL model_registry -> engines/prediction/
        │
        └──────────────────► [Portfolio Optimizer & Explainable Research]
                               • Covariance shrinkage + constrained optimization + integer-share rounding
                               • Emits PENDING TradeProposals -> Human Approval + RiskEngine gates
                               • DB-grounded Research Assistant (backend/app/ai/) + Next.js Workbench
```

---

## 5. Database Schema & Migration Proposals (Post-`2503e1eb9769`)

All migrations extend Revision `2503e1eb9769 (head)` sequentially, retain backward compatibility with existing Phase 0 endpoints, define explicit foreign keys, `CHECK` constraints, and indexes, and explicitly reverse PostgreSQL enums/constraints in `downgrade()`.

### 5.1 Proposed Schema Additions & Evolutions

1. **Migration A (`Stage 1.1` — Implemented as `4adebb6a26ed` on `stockpile_test_db`):** Survivorship-Safe Universe, Non-Overlapping Index Membership & Provenance:
   - Alter `instruments`: add `listing_status` (`ACTIVE|DELISTED|SUSPENDED|MERGED`, server default `ACTIVE`), `listed_date` (`Date`, nullable), `delisted_date` (`Date`, nullable), `is_synthetic` (`Boolean`, default `false`), plus `ck_instruments_delisted_after_listed`.
   - Alter `market_prices` & `market_indices`: add `turnover_inr` (`Numeric(20, 2)`), `deliverable_pct` (`Numeric(6, 2)`), `upper_circuit`/`lower_circuit` (`Numeric(16, 4)`), `is_suspended`, `is_synthetic`, widen `source` to `String(64)`, and enforce finite positive OHLC, OHLC envelope (`high >= max(open, close)`, `low <= min(open, close)`), non-negative volume, and circuit/deliverable `CHECK` constraints.
   - Create **`index_constituents`**: `(id, index_name, instrument_id FK->instruments.id, effective_from Date, effective_to Date NULL, weight Numeric(8,4) NULL, source String(64), provenance_tier, is_official_feed, is_synthetic, retrieved_at DateTime(tz))`, `CHECK (effective_to IS NULL OR effective_to > effective_from)`, biconditional tier checks, and PostgreSQL `btree_gist` `ExcludeConstraint` (`excl_index_constituents_no_overlap`) enforcing non-overlapping `[effective_from, effective_to)` intervals.
   - Create **`ingestion_batches`**: `(id UUID, dataset_type, source String(64), provenance_tier, is_official_feed Boolean, is_synthetic Boolean, checksum_sha256 String(64), rows_total Int, rows_inserted Int, rows_skipped Int, rows_rejected Int, status, started_at DateTime(tz), completed_at DateTime(tz), metadata JSONB)` with `UNIQUE (dataset_type, source, checksum_sha256)`, SHA-256 regex check, and biconditional tier/synthetic consistency `CHECK`s.

2. **Migration B (`Stage 1.2`) — Corporate Actions & Point-in-Time Fundamental Lineage:**
   - Create **`corporate_actions`**: `(id BigInt PK, instrument_id FK->instruments.id, action_type Enum(SPLIT,BONUS,DIVIDEND,RIGHTS,MERGER,SYMBOL_CHANGE), ex_date Date, record_date Date NULL, ratio_numerator Numeric(14,6) NULL, ratio_denominator Numeric(14,6) NULL, cash_amount Numeric(14,4) NULL, source String(64), is_synthetic Boolean, retrieved_at DateTime(tz))`, unique `(instrument_id, action_type, ex_date)`, `CHECK (ratio_numerator IS NULL OR ratio_numerator > 0)` & `CHECK (ratio_denominator IS NULL OR ratio_denominator > 0)`.
   - Create **`market_cap_history`** (or attach daily `shares_outstanding`, `market_cap_cr`): `(id BigInt PK, instrument_id FK, trading_date Date, shares_outstanding BigInteger, market_cap_inr Numeric(22,2), source String(64), retrieved_at DateTime(tz))`, unique `(instrument_id, trading_date)`.
   - Evolve **`fundamentals`**: drop/replace unique constraint `(instrument_id, fiscal_year, fiscal_quarter)` with `(instrument_id, fiscal_year, fiscal_quarter, filing_revision, is_consolidated)` (`filing_revision Integer default 1`), add `is_consolidated Boolean default true`, `is_restated Boolean default false`, `is_synthetic Boolean default false`, `retrieved_at DateTime(tz)`, and canonical raw statement columns: `total_assets`, `current_assets`, `current_liabilities`, `long_term_debt`, `total_liabilities`, `retained_earnings`, `operating_cash_flow`, `gross_profit`, `shares_outstanding` (`Numeric(20, 2)` / `Numeric(18, 2)`). Add `CHECK (published_at IS NULL OR CAST(published_at AT TIME ZONE 'Asia/Kolkata' AS DATE) >= period_end_date)` (soft-flagged on legacy rows if needed, enforced on new ingestion).

3. **Migration C (`Stage 1.3`) — Owned Backtesting Runs, Equity Curve & Trade Ledger:**
   - Alter **`backtest_runs`**: add `user_id UUID FK->users.id ON DELETE CASCADE` (nullable during migration backfill, `NOT NULL` enforced for API queries/new inserts), `status String(24)` (`PENDING|RUNNING|COMPLETED|FAILED|CANCELLED`), `error_message String(1000) NULL`, `universe_spec JSONB`, `benchmark_name String(64) default 'NIFTY 50'`, `dataset_source String(64)`, `is_synthetic Boolean default false`, `methodology_version String(32)`, `calmar_ratio Float NULL`, `profit_factor Float NULL`, `turnover Float NULL`, `total_charges Numeric(20, 2) NULL`, `total_slippage Numeric(20, 2) NULL`, `validation_report JSONB` (walk-forward & bias-check summary), `completed_at DateTime(tz) NULL`, index `ix_backtest_runs_user_created (user_id, created_at)`.
   - Create **`backtest_equity_points`**: `(id BigInt PK, backtest_id UUID FK->backtest_runs.id ON DELETE CASCADE, trading_date Date, portfolio_value Numeric(20,2), cash_balance Numeric(20,2), invested_value Numeric(20,2), benchmark_value Numeric(20,2), drawdown Float, daily_return Float, regime String(16) NULL)`, unique `(backtest_id, trading_date)`.
   - Alter **`backtest_trades`**: add `slippage Numeric(14, 6) NULL`, `stt Numeric(14, 6) NULL`, `stamp_duty Numeric(14, 6) NULL`, `other_charges Numeric(14, 6) NULL`, `holding_days Integer NULL`, `exit_reason String(32) NULL`, `signal_score Float NULL`.

4. **Migration D (`Stages 1.4–1.7`) — Factor Studies, Daily Market Regimes, Richer ML Registry & Optimization Runs:**
   - Create **`market_regimes`**: `(id BigInt PK, benchmark_name String(64), trading_date Date, regime String(16), confidence Float, indicators JSONB, is_synthetic Boolean, created_at DateTime(tz))`, unique `(benchmark_name, trading_date)`.
   - Create **`factor_research_runs`**: `(id UUID PK, user_id UUID FK->users.id, name String(128), universe_spec JSONB, start_date Date, end_date Date, horizon_sessions Int, ic_summary JSONB, quintile_returns JSONB, turnover_summary JSONB, dataset_source String(64), is_synthetic Boolean, created_at DateTime(tz))`.
   - Alter **`model_registry`** & **`ml_predictions`**: on `model_registry`, add `artifact_sha256 String(64) NULL`, `is_production_valid Boolean default false`, `status String(32) default 'diagnostic_only'`, `calibration_method String(32) NULL`, `calibration_metrics JSONB` (`brier_skill_score`, `ece`, `log_loss`), `walk_forward_summary JSONB`, `promotion_audit JSONB`; on `ml_predictions`, add `registry_id UUID FK->model_registry.id NULL`, `shap_values JSONB` (top signed per-feature contributions), `is_synthetic Boolean default false`, `data_coverage Float NULL`.
   - Create **`optimization_runs`**: `(id UUID PK, user_id UUID FK->users.id, portfolio_id UUID FK->portfolios.id, objective String(32), status String(24), capital_budget Numeric(20,2), target_weights JSONB, integer_orders JSONB, expected_metrics JSONB, constraints_applied JSONB, proposal_ids JSONB, warnings JSONB, created_at DateTime(tz))`.

---

## 6. Research Methodology & Mathematical Definitions

All quantitative computation executes in deterministic Python / NumPy / Pandas / SciPy. LLMs never compute, adjust, or interpolate numbers.

### 6.1 Corporate-Action Normalization (`Stage 1.2`)
For an evaluation date $t$ and an action $a$ with `ex_date` $e \le t$ (`ratio` $R_a = \text{numerator}/\text{denominator}$, e.g., $2\text{-for-}1$ split $\Rightarrow R_a = 2$, $1\text{-for-}1$ bonus $\Rightarrow R_a = 2$):
- **Cumulative backward price factor** on date $\tau \le t$ as seen on $t$:
  $$F_t(\tau) = \prod_{\tau < e \le t} \frac{1}{R_a}$$
- Split/bonus-adjusted price on $\tau \le t$ equals $P^{\text{adj}}_t(\tau) = P^{\text{raw}}(\tau) \cdot F_t(\tau)$ (`open, high, low, close`) and volume scales inversely $V^{\text{adj}}_t(\tau) = V^{\text{raw}}(\tau) / F_t(\tau)$ so rupee turnover stays invariant.
- **Cash dividends:** Price series for return/factor research uses total-return reinvestment factor $(P_{e-1} - D_e)/P_{e-1}$ strictly when $e \le t$; execution simulation credits dividend cash directly into `cash_balance` on `ex_date` (or `record_date + settlement` per documented rule) across shares held before `ex_date`.

### 6.2 Multi-Stock Quantitative Factor Definitions (`Stage 1.4`)
Reusing and extending [factors.py](file:///d:/Projects/StockPile/backend/app/engines/quant/factors.py):
- **Cross-Sectional Evaluation Date $t$:** Only instruments listed (`listed_date <= t` and (`delisted_date IS NULL` or `delisted_date >= t`)) with valid non-stale price/fundamental records on $t$ enter the universe $U_t$.
- **Factors (cross-sectional percentile ranks $\in (0, 1]$, min universe size $\ge 20$ for research studies, $\ge 2$ for API sanity fallback):**
  - **Value:** composite rank of $E/P$ (`1/pe_ratio`), $B/P$ (`1/pb_ratio`), $\text{FCF}/MCap_t$ using point-in-time market cap $MCap_t = \text{close}_t \cdot \text{shares}_t$.
  - **Momentum (12-1):** $(1 + R_{252, t}) / (1 + R_{20, t}) - 1$, where total returns adjust for splits/dividends strictly known $\le t$.
  - **Quality:** cross-sectional rank across `roe`, `roce`, `operating_margin`, and evaluable `piotroski_f_score` (`>= 5` criteria; otherwise excluded rather than coerced to `0`).
  - **Low Volatility:** inverse of 60-session annualized realized volatility $1 / \sigma_{60, t}$.
  - **Size:** inverse point-in-time market capitalization $1 / MCap_t$.
- **Evaluation Statistics (for forward horizon $h \in \{5, 20, 60\}$ open-to-close net returns):**
  - Daily **Rank IC**: Spearman $\rho_t(\text{factor}_{i, t}, r^{\text{fwd}}_{i, t+1 \to t+h})$.
  - **Mean IC**, **ICIR** $= \bar{\rho} / s_{\rho}$, Newey-West HAC $t$-statistic (accounts for overlapping $h$-day return autocorrelation!).
  - **Long-Only Decile/Quintile Portfolio Spread** ($Q_5 - Q_1$ raw spread + **turnover-adjusted long-$Q_5$ net alpha** over benchmark after `IndianTradingCosts`, since shorting equities is disabled in StockPile).

### 6.3 Causal Market Regime Detection (`Stage 1.5`)
Vectorize [MarketRegime.detect](file:///d:/Projects/StockPile/backend/app/engines/quant/factors.py#L233-L325) into `detect_series(index_df, vix_df)` using exclusively causal rolling statistics (`SMA50`, `SMA200`, 20d realized vol, `cummax` drawdown up to $t$, and strictly non-future `VIX` lagged $\le 5$ sessions):
- States: `CRISIS` ($\text{DD}_t < -20\%$ or fresh `VIX` $> 30$), `BULL` ($P_t > \text{SMA50}_t > \text{SMA200}_t$ and $\sigma_{20,t} < 25\%$, or $P_t > \text{SMA200}_t$), `BEAR` ($P_t < \text{SMA50}_t < \text{SMA200}_t$ or $P_t < \text{SMA200}_t$), `SIDEWAYS`, or `UNKNOWN` during `< 200`-bar warmup.
- **Ablation Requirement:** Phase 0 static weights (`0.30F + 0.25T + 0.20M + 0.10N + 0.15Q`) remain the default until regime-adaptive weights (`get_regime_weights`) demonstrate higher out-of-sample Sharpe / lower max drawdown after turnover costs in Stage 1.5 walk-forward tests.

### 6.4 Constrained Portfolio Optimization (`Stage 1.7`)
For an eligible equity set $i \in \{1,\dots,N\}$ passing `RiskEngine` eligibility (not suspended, data age $\le 2$ sessions, 20d ADV $\ge 10,000$):
- Estimate shrinkage annualized covariance $\hat{\Sigma}_t = (1-\lambda)S_t + \lambda F_t$ (Ledoit-Wolf shrinkage via `sklearn.covariance.LedoitWolf` already present with scikit-learn/scipy — zero heavy solver requirement for continuous bounds!) over overlapping valid trading sessions ($\ge 60$ daily returns).
- **Continuous Portfolio Weight Program** (long-only, no leverage):
  - Decision vector $\mathbf{w} \in \mathbb{R}_{\ge 0}^N$:
    - $0 \le w_i \le 0.20$ (single-stock cap `<= 20%`)
    - $\sum_{i \in S_k} w_i \le 0.35$ for every sector $S_k$ (sector cap `<= 35%`)
    - $\sum_{i=1}^N w_i \le 0.90$ (`>= 10%` cash reserve preserved!)
    - Objective options:
      1. `MIN_VOL`: $\min_{\mathbf{w}} \mathbf{w}^\top \hat{\Sigma}_t \mathbf{w} + \gamma \|\mathbf{w} - \mathbf{w}_{\text{cur}}\|_2^2$
      2. `MAX_SHARPE` / `MEAN_VARIANCE`: $\min_{\mathbf{w}} -\mathbf{w}^\top (\boldsymbol{\mu}_t - r_f \mathbf{1}) + \frac{\kappa}{2}\mathbf{w}^\top \hat{\Sigma}_t \mathbf{w} + \gamma \|\mathbf{w} - \mathbf{w}_{\text{cur}}\|_2^2$ (requires non-null signal expected return inputs)
      3. `RISK_PARITY`: equalize marginal risk contributions $w_i (\hat{\Sigma}_t \mathbf{w})_i$ subject to hard stock/sector/cash caps.
- **Whole-Share Capital-Feasible Rounding Layer:**
  - Converts $\mathbf{w}^*$ under portfolio equity $V$ (`INR 5,000` default paper capital or larger paper simulation capital) into **integer share quantities** $q_i \in \mathbb{Z}_{\ge 0}$ that satisfy every hard `RiskEngine.validate_trade` constraint (`quantity * price >= INR 500` where `min_position_value` applies, cash + buy statutory costs $\le$ investable cash, stock $\le 20\%$, sector $\le 35\%$, drawdown halt, ADV check).
  - **Small-Capital Boundary Disclosure:** With `V = INR 5,000`, `20%` stock cap = `INR 1,000` max per equity and `10%` minimum cash buffer leaves `<= INR 4,500` across `4–9` discrete positions; stocks priced `> INR 1,000/share` or fractional optimal weights `< INR 500` are explicitly excluded with transparent diagnostics (`reason: "Share price exceeds 20% cap on current capital"`).

---

## 7. Backtesting & Validation Methodology (`Stage 1.3`)

1. **Strict Causal Chronological Simulation Loop:**
   - Iterate trading calendar dates $t \in [D_{\text{start}}, D_{\text{end}}]$ from NSE calendar + benchmark sessions.
   - At $t$ **after close**, strategies see ONLY bars $\tau \le t$, corporate actions with `ex_date <= t`, and fundamentals with effective IST filing date $\le t$.
   - Any entry/exit signal emitted at $t$ generates an order queued for session $t+1$ **open** (`MarketPrice.open[t+1]`):
     * **No-fill conditions:** Missing bar on $t+1$, `is_suspended == True`, zero volume, limit-locked open (`open == high == low == upper_circuit` for BUY or `== lower_circuit` for SELL), or quantity $> \text{max\_participation} \times V_{t}$ (configurable liquidity cap, default `5%` of session volume + hard ADV `< 10,000` veto when risk gates enabled).
     * **Fill model:** Uses [PaperBroker](file:///d:/Projects/StockPile/backend/app/portfolio/manager.py#L384-L505) Decimal arithmetic (`PRICE_QUANT=0.0001`, `FEE_QUANT=0.000001`, `CASH_QUANT=0.01`, `ROUND_HALF_UP`), slippage (`0.05%` default), and full `IndianTradingCosts` (`STT` 0.1% sell, exchange `0.00345%`, SEBI `0.0001%`, GST `18%`, stamp duty `0.015%` buy).
     * **Corporate Action Replay on Open Holdings:** On `ex_date`, open share quantities multiply by split/bonus ratio (fractional residual paid at adjusted cash value and recorded in audit notes) and ex-date dividends credit net cash; delisted holdings force exit at final tradable close (with explicit `FORCED_DELISTING` penalty/warning if halted with no exit price).
2. **Metrics Unification (Resolving `BacktestMetrics` vs `RiskEngine` Drift):**
   - Replace naive `ddof=0` Sharpe and conditional `excess < 0` Sortino in [BacktestMetrics](file:///d:/Projects/StockPile/backend/app/portfolio/manager.py#L512-L594) with Stage 0.3 [RiskEngine](file:///d:/Projects/StockPile/backend/app/engines/risk/engine.py) definitions: annualized sample volatility ($\text{ddof}=1$), full-sample LPM2 Sortino ($\sqrt{\frac{1}{T}\sum \min(0, e_t)^2}$), $W_0=1.0$ drawdown, CAGR, Calmar ratio (`CAGR / |MaxDD|`), **annualized** benchmark CAGR comparison (`benchmark_cagr` + active spread vs cumulative `benchmark_return`), Beta & Jensen's Alpha, turnover %, and total fee/slippage drag %.
3. **Walk-Forward Strategy Validation:** Run out-of-sample anchored/rolling walk-forward parameter selection cleanly separated from holdout periods so strategy parameters are never tuned on the full backtest horizon.

---

## 8. ML Research, Validation & Promotion Gates (`Stage 1.6`)

Phase 1 preserves Stage 0.3 purged chronological training (`FrozenEstimator` + validation-only calibration) while enforcing multi-stock panel discipline and strict promotion gating:

1. **Multi-Stock Panel Construction (`ml/features/panel_builder.py`):**
   - Builds `(instrument_id, date)` rows strictly over survivorship-free universe intervals.
   - Cross-sectional rank/z-score features (`_cs_pct`) are grouped **strictly per single `date`** (never across future dates or train/test boundaries).
   - Target remains forward 20-session `next_open`-to-`close` excess return over `NIFTY 50` net of `cost_threshold = 0.005` (`TargetBuilder`), aligned on trading dates with purge gaps `>= horizon` (`>= 25` recommended buffer).
2. **Validation Protocol:**
   - 3-way purged chronological walk-forward (`walk_forward_train_val_test_splits`) requiring per-fold production minimums (`train >= 504`, `val >= 126`, `test >= 126` rows, `>= 50/20/20` samples per binary class) plus final **locked unseen holdout test block**.
   - **Never tune hyperparameters (`Optuna`) or calibrate (`CalibratedClassifierCV`) on any fold's test block or the locked final holdout.**
3. **Mandatory Promotion Criteria (ALL Must Pass Before `ModelRegistry.is_active = True`):**
   - `dataset_is_synthetic == False` (synthetic-trained models are **permanently blocked** from `is_active=True`; capped at `status="diagnostic_only"`).
   - Multi-fold OOS **Mean ROC-AUC** $\ge 0.54$ with $\ge 70\%$ of folds $> 0.50$.
   - Probability calibration: positive **Brier Skill Score** ($\text{BSS} > 0$) and **Expected Calibration Error (`ECE`, 10 quantile bins)** $\le 0.06$ on OOS folds.
   - Economic sanity: top-quintile long-only simulated OOS **backtest Sharpe** exceeds equal-weight universe baseline net of full `IndianTradingCosts` and `0.05%` slippage across `>= 3` walk-forward folds.
   - Integrity: deterministic **SHA-256 checksum** (`artifact_sha256`), schema feature match, and verified **SHAP explainer attribution** check passing on test rows.
   - Until all gates pass on a real licensed multi-stock dataset, runtime `AnalysisResult.scores.ml_score` remains honestly `None`.

---

## 9. API Contracts (`/api/v1/*`)

All endpoints mount under `/api/v1` (preserving exact Next.js runtime proxy `^/api/v1` enforcement and `get_current_user` + `user_id` ownership filtering):

| Router / Prefix | Endpoints | Request / Response Guarantees |
| :--- | :--- | :--- |
| `/api/v1/data` | `GET /batches`, `POST /ingest/csv` *(admin/local dev only, disabled in prod unless authorized)*, `GET /corporate-actions/{symbol}` | Paginated provenance metadata (`source`, `is_official_feed`, `is_synthetic`, `checksum_sha256`, `retrieved_at`); zero external network calls by default |
| `/api/v1/backtests` | `POST /`, `GET /`, `GET /{id}`, `GET /{id}/trades`, `GET /{id}/equity-curve`, `DELETE /{id}` | `POST /` validates finite positive capital, `start_date < end_date`, strategy allow-list (`422` otherwise); `GET`/`DELETE` enforce `BacktestRun.user_id == current_user.id` (`404` IDOR isolation); returns `is_synthetic`, `dataset_source`, `warnings`, `total_charges`, `metrics` |
| `/api/v1/research` | `POST /factors/evaluate`, `GET /factors`, `GET /factors/{id}` | Runs `FactorResearchEngine` over DB universe/date window; returns IC, ICIR, Newey-West $t$-stats, quintile returns, turnover, and `is_synthetic` provenance |
| `/api/v1/market` | `GET /regime`, `GET /regime/history` | Returns causal latest `MarketRegime` + daily series (`BULL|BEAR|SIDEWAYS|CRISIS|UNKNOWN`), VIX staleness flag, and active weight vector |
| `/api/v1/models` | `GET /`, `GET /{id}`, `GET /predictions/{symbol}` | Lists `ModelRegistry` entries (`status`, `is_production_valid`, `is_active`, `calibration_metrics`, `walk_forward_summary`) + top SHAP feature contributions (`ml_predictions`) |
| `/api/v1/portfolio` | `POST /optimize` (with `portfolio_id`), `GET /optimizations/{id}`, `POST /optimizations/{id}/create-proposals` | Computes constrained target weights + whole-share integer deltas; `create-proposals` strictly creates **`PENDING`** `TradeProposal` entries (`idempotency_key`, 2-day expiry) — never executes trades |
| `/api/v1/assistant` | `POST /query` | DB-grounded RAG querying persisted user `Portfolio`/`RiskReport`/`BacktestRun`/`StockAnalysis`/`MLPrediction` context (`confidence`, `sources` citations, non-advisory disclaimer); rejects order-execution requests |

---

## 10. Security, Reliability & Operational Considerations

- **IDOR & Multi-User Isolation:** Backfill and enforce `user_id == current_user.id` on `BacktestRun`, `BacktestEquityPoint`, `BacktestTrade`, `FactorResearchRun`, and `OptimizationRun` (`404` on foreign UUIDs, matching Phase 0 `Portfolio` behavior).
- **Safe Model Artifact Loading:** `backend/app/engines/prediction/` must verify `artifact_sha256` against PostgreSQL `model_registry` and restrict loading paths strictly to `Path(settings.ml_model_dir).resolve()` before unpickling via `joblib.load`; reject any path-traversal or checksum mismatch before deserialization (prevents pickle arbitrary code execution).
- **Compute Isolation & Bounded DoS Surface:** Heavy backtests, factor IC sweeps, and ML training run asynchronously/bounded with row/date-range limits (`max_universe <= 500`, `max_concurrent_runs_per_user = 2`, explicit CPU/query timeouts) so heavy analytical queries never starve FastAPI worker event loops; training scripts (`ml/`) run via CLI/worker jobs outside interactive HTTP request handlers.
- **LLM & Synthetic Watermark Boundaries:** Grounded Research Assistant (`backend/app/ai/`) operates strictly read-only against PostgreSQL facts, injects explicit non-advisory + synthetic data warnings into responses, and exposes zero callable trade-execution tools.

---

## 11. Frontend Integration Plan

Preserve [AppShell](file:///d:/Projects/StockPile/frontend/components/layout/AppShell.tsx), [ApiClient](file:///d:/Projects/StockPile/frontend/services/api.ts), memory-only JWT tokens, `HttpOnly` refresh cookies, `PAPER` banners, and [format.ts](file:///d:/Projects/StockPile/frontend/lib/format.ts) `null`/`NaN`-safe helpers:
1. **Navigation ([Sidebar.tsx](file:///d:/Projects/StockPile/frontend/components/layout/Sidebar.tsx)) & Pages:**
   - **`/backtesting`:** Strategy config form, universe/cost assumptions (`IndianTradingCosts` toggle transparency), equity curve vs benchmark chart + drawdown chart (`lightweight-charts` / `recharts`), metric cards (`CAGR`, `Sharpe`, `Sortino`, `Max DD`, `Calmar`, `Win Rate`, `Turnover`, `Total Charges`), trade ledger table, and persistent **`SYNTHETIC RESEARCH DATA` watermark** whenever `is_synthetic === true`.
   - **`/quant-research`:** Multi-factor quintile return bar chart, rolling IC / ICIR table, factor correlation matrix, and interactive `MarketRegime` historical band chart (`BULL`/`BEAR`/`SIDEWAYS`/`CRISIS`) + static-vs-regime ablation table.
   - **Updates to `/stock-analysis` & New `/models` View:** Display calibrated ML probability, confidence band, top positive/negative **SHAP waterfall/bar drivers**, active `ModelRegistry` badge (`active` vs `diagnostic_only` vs `disabled / None`), calibration ECE & fold summary.
   - **Updates to `/portfolio` & `/risk-centre`:** Portfolio Optimization panel (`MIN_VOL`, `MAX_SHARPE`, `RISK_PARITY`) showing current vs target allocation weights, cap bindings (`20%`/`35%`/`10%` cash), disclosed excluded high-price stocks on `INR 5,000` capital, and a **"Stage as Pending Proposals"** CTA routing directly to `/approvals` for human review.
   - **Updates to `/assistant`:** Grounded citation chips linking directly to DB `stock_analyses`, `backtest_runs`, `risk_reports`, and `ml_predictions`.

---

## 12. Dependency & Infrastructure Requirements

- **Dependency Split Preservation (`backend/requirements.txt` vs `backend/requirements-ml.txt`):**
  - Keep core runtime `.venv` light (`FastAPI`, `SQLAlchemy`, `Pandas`, `NumPy`, `SciPy`): `scipy.optimize.minimize` (SLSQP) handles Stage 1.7 continuous weight optimization cleanly without adding `cvxpy`/`pyportfolioopt` to core runtime unless needed later!
  - Offline ML/research packages (`scikit-learn==1.6.1`, `xgboost==2.1.3`, `lightgbm==4.5.0`, `shap==0.46.0`, `optuna==4.1.0`) stay isolated in `backend/requirements-ml.txt` (`%TEMP%\stockpile-ml-venv` or dedicated ML worker container). Note: if FastAPI serves runtime inference directly in Phase 1.6+, evaluate either lightweight ONNX runtime (`onnxruntime`) or isolated `scikit-learn` + `xgboost` inference service rather than loading PyTorch (`torch==2.5.1`) into the core API container.
- **Python Version Alignment:** Target Python `3.11+` (`pyproject.toml` `>=3.11`, current `.venv` `3.11.9`); upgrade container base image only intentionally when all pinned ML wheels verify on `3.12`.
- **Pre-Stage-1 Hygiene Separation:** Existing `70` Ruff lint items across untouched Phase 0 scaffolding and the `docker-compose.yml` frontend standalone mismatch (from Stage 0.7 QA) should either be cleaned up in a small dedicated housekeeping commit or resolved explicitly before containerized Phase 1 deployment, never mixed invisibly into Stage logic.

---

## 13. Key Risks, Assumptions & Unresolved Decisions

| Risk / Unresolved Decision | Impact | Mitigation / Decision Gate |
| :--- | :--- | :--- |
| **Provider Licensing & Cost** | Unlicensed feeds (`yfinance`, unapproved scraping) block genuine real-world backtest/ML validation | Complete vendor/archive licensing checklist before trusting any backtest/ML result for market decisions |
| **Survivorship Bias in Public CSVs** | Public equity lists typically show currently active tickers (`EQUITY_L.csv`), inflating historical returns by excluding bankrupt/delisted firms | Model `listing_status`, `delisted_date`, `index_constituents` intervals in Stage 1.1; flag universe completeness explicitly (`survivorship_free: bool`) on every `BacktestRun` |
| **Small-Capital Integer Constraints (`INR 5,000`)** | Stocks priced `> INR 1,000` exceed `20%` single-stock cap (`INR 1,000`), and 2–4 discrete holdings limit diversification/optimization fidelity | Explicitly separate multi-stock strategy research validation (`e.g. INR 10,00,000` simulation config) from user `INR 5,000` paper portfolio execution sizing, disclosing discrete cap feasibility |
| **Fundamental Restatement (`as_reported` vs `restated`)** | Backfilling restated statements overwrites point-in-time historical EPS/ROE | Enforce `(filing_revision, published_at)` versioned rows in Stage 1.2 |
| **Docker Runtime Untested on Host** | Local Windows host lacks Docker daemon | Validate fixed `docker-compose.yml` + `.dockerignore` on a Docker host prior to staging |

---

## 14. Ordered Implementation Roadmap (`Stages 1.1 – 1.8`)

### Stage 1.1 — Point-in-Time Historical Market-Data, Universe Membership & Provider Contracts
1. **Objective:** Establish survivorship-aware instrument universe history, OHLCV data-quality constraints, ingestion batch provenance, and provider-agnostic historical interfaces without enabling live external network fetches.
2. **Exact Scope:**
   - Add `listing_status`, `listed_date`, `delisted_date`, `is_synthetic`, `index_constituents`, `ingestion_batches`, and circuit/suspension/turnover columns on `market_prices` via new Alembic migration over `2503e1eb9769`.
   - Extend [providers/base.py](file:///d:/Projects/StockPile/backend/app/data/providers/base.py) with historical universe/index/corporate-action contracts; add deterministic `SyntheticResearchProvider` (`is_synthetic=True`) + local NSE bhavcopy/constituent CSV parser without network assumptions; add `/api/v1/data/batches`.
3. **Files / Modules Likely to Change:** `backend/app/database/models/instrument.py`, `backend/app/database/models/market_data.py`, `backend/app/database/models/__init__.py`, new `backend/migrations/versions/*`, `backend/app/data/providers/{base,nse,synthetic}.py`, `backend/app/data/ingestion/{instrument_loader,price_loader,index_loader}.py`, `backend/app/data/validation/validators.py`, `backend/app/api/{market,schemas}.py`, `tests/`.
4. **Dependencies:** Phase 0 Stage 0.7 baseline (`2503e1eb9769 (head)`).
5. **Tests & Measurable Acceptance Criteria:**
   - Clean Alembic `upgrade`/`downgrade`/`upgrade`/`check` on `stockpile_test_db` (`0` schema drift).
   - Unit & DB tests proving an instrument delisted on $D_0$ appears in queries for $t \le D_0$ and exits universe for $t > D_0$; `SyntheticResearchProvider` always sets `is_synthetic=True, is_official_feed=False`; duplicate ingestion batches remain idempotent (`0` duplicate rows); `analysis_allow_provider_fallback=False` remains intact.
6. **Risks & Rollback:** Additive schema columns + two new tables are cleanly reversible via `alembic downgrade 2503e1eb9769`; default `listing_status='ACTIVE'` preserves existing Phase 0 behavior.

### Stage 1.2 — Corporate Actions & Point-in-Time Fundamental Filing Lineage
1. **Objective:** Support split/bonus/dividend/merger corporate-action tracking, strictly backward point-in-time OHLCV normalization, historical shares/market-cap series, and non-overwriting fundamental filing revisions (`published_at`).
2. **Exact Scope:**
   - Add `corporate_actions`, `market_cap_history`, filing-revision uniqueness `(instrument_id, fiscal_year, fiscal_quarter, filing_revision, is_consolidated)`, and canonical Piotroski/Altman balance-sheet columns on `fundamentals`; export `QuarterlyResult` cleanly.
   - Implement deterministic backward-only adjuster in [backend/app/data/normalization/](file:///d:/Projects/StockPile/backend/app/data/normalization/__init__.py) (`adjust_ohlcv_as_of(prices_df, actions_df, as_of_date)`) + dividend/split cashflow schedule helper and fundamental loader/validator updates (`>= period_end_date` check on `published_at`).
3. **Files / Modules Likely to Change:** `backend/app/database/models/{fundamental,market_data,__init__}.py`, new `backend/migrations/versions/*`, `backend/app/data/normalization/{adjuster,corporate_actions}.py`, `backend/app/data/ingestion/fundamental_loader.py` (new), `backend/app/data/validation/validators.py`, `backend/app/api/market.py`, `tests/`.
4. **Dependencies:** Stage 1.1 (`instruments`, `market_prices`, `ingestion_batches`).
5. **Tests & Measurable Acceptance Criteria:**
   - Known-answer tests: a `2:1` split on `ex_date = D_s` preserves raw `MarketPrice` prices before/after $D_s$, scales `as_of >= D_s` historical `open/high/low/close` by `0.5` and `volume` by `2.0`, and **leaves prices unadjusted when queried with `as_of < D_s`** (proving zero future split leakage).
   - Restatement test: filing `revision=1` (`published_at=T1`) and `revision=2` (`published_at=T2`) coexist in `fundamentals`; point-in-time query at `T1 <= t < T2` retrieves `revision=1` only.
6. **Risks & Rollback:** Updating unique constraint on `fundamentals` requires careful data-preserving index swap in migration `upgrade`/`downgrade`; no Phase 0 fundamental API response fields removed.

### Stage 1.3 — Deterministic Backtesting Engine, Execution Simulator & Metrics Unification
1. **Objective:** Replace `/api/v1/backtests/` stubs with a DB-persisted, bias-guarded historical simulation engine reproducing Indian delivery execution, corporate-action replay, unified `RiskEngine` metrics, and user-owned DB results.
2. **Exact Scope:**
   - Evolve `backtest_runs` (`user_id`, `status`, `dataset_source`, `is_synthetic`, `validation_report`, `total_charges`, `turnover`, etc.), `backtest_equity_points`, and `backtest_trades` (`slippage`, `stt`, `stamp_duty`, `exit_reason`, `holding_days`).
   - Build [backend/app/backtesting/](file:///d:/Projects/StockPile/backend/app/backtesting/__init__.py) (`engine.py`, `execution.py`, `metrics.py`, `strategies.py`, `service.py`) modeling `T` close signal -> `T+1` open fill, Decimal `IndianTradingCosts`, slippage, circuit-lock/zero-volume/ADV caps, `ex_date` split/bonus/dividend replay, delisting force-exit, and unified Stage 0.3 metrics (`ddof=1` Sharpe, full-sample LPM2 Sortino, annualized benchmark CAGR & Jensen Alpha).
   - Replace placeholder routes in [endpoints.py](file:///d:/Projects/StockPile/backend/app/api/endpoints.py) with DB-backed, IDOR-protected `POST/GET/DELETE /api/v1/backtests/*`.
3. **Files / Modules Likely to Change:** `backend/app/database/models/backtest.py`, new Alembic migration, `backend/app/backtesting/*.py`, `backend/app/portfolio/manager.py` (`BacktestMetrics` reconciled cleanly), `backend/app/api/{endpoints,schemas}.py`, `tests/`.
4. **Dependencies:** Stages 1.1 & 1.2 + Phase 0 `PaperBroker`/`IndianTradingCosts`/`RiskEngine`.
5. **Tests & Measurable Acceptance Criteria:**
   - Look-ahead canary test: modifying prices/actions strictly after `t` leaves signals and trades on `<= t` **bit-identical**; equity conservation `cash_t + sum(qty * close_t) == nav_t` holds every session to `<= ₹0.01`; buy+sell statutory costs reconcile to `IndianTradingCosts` within `0.000001`.
   - Delisted stock test + split-holding continuity test + `>= 10` backtest metrics reconciliation tests vs `RiskEngine` (`ddof=1`, LPM2 Sortino) + cross-user `404` IDOR isolation test.
6. **Risks & Rollback:** Long backtest runs can block event loops if run inline -> enforce bounded universe/date ranges + threadpool (`asyncio.to_thread`) execution; old stub routes can be guarded cleanly behind schema additions.

### Stage 1.4 — Multi-Stock Quantitative Factor Research & Statistical Validation
1. **Objective:** Evaluate multi-factor signals (Value, Momentum 12-1, Quality, Low Volatility, Size) cross-sectionally across historical universes with statistical significance, IC decay, and cost-adjusted quintile performance.
2. **Exact Scope:**
   - Build `FactorResearchEngine` extending [factors.py](file:///d:/Projects/StockPile/backend/app/engines/quant/factors.py) to consume `market_cap_history` + Stage 1.2 point-in-time financials/prices over `U_t`.
   - Compute daily Spearman Rank IC / Pearson IC, ICIR, Newey-West HAC $t$-stats, sector-neutralized factor scores, quintile portfolio returns ($Q_5 - Q_1$ & long-$Q_5$ net of `IndianTradingCosts`), and monthly/quarterly factor turnover.
   - Persist `factor_research_runs` and expose `POST/GET /api/v1/research/factors/*`.
3. **Files / Modules Likely to Change:** `backend/app/engines/quant/{factors,research}.py`, `backend/app/database/models/analysis.py` (or new `research.py` model), new migration, `backend/app/api/{endpoints,schemas}.py`, `tests/`.
4. **Dependencies:** Stages 1.1, 1.2, 1.3.
5. **Tests & Measurable Acceptance Criteria:**
   - Synthetic planted-signal test verifies factor IC $> 0$ & top-quintile beat at expected sign (`Newey-West t` validated vs `statsmodels`/explicit HAC reference formula); pure noise synthetic series yields mean IC near `0` and triggers explicit "statistically insignificant" warning; `< 50%` coverage stocks excluded without `0.5` imputation; multi-user IDOR `404` checks pass.
6. **Risks & Rollback:** Multiple-testing / p-hacking over factor combinations -> always log number of trials tested (`trials_count` / deflated Sharpe note) and keep Stage 0.3 `MultiFactorModel.score` contract intact.

### Stage 1.5 — Causal Market-Regime Detection & Weight-Adaptation Ablation
1. **Objective:** Add causal historical `MarketRegime` series generation, PostgreSQL persistence, `/api/v1/market/regime*` endpoints, and walk-forward ablation testing static vs regime-adaptive weights.
2. **Exact Scope:**
   - Extend `MarketRegime` in [factors.py](file:///d:/Projects/StockPile/backend/app/engines/quant/factors.py) with causal `detect_series(index_df, vix_df)` (`SMA50`, `SMA200`, 20d vol, `cummax` drawdown, lagged VIX) and explicit handling of all 5 states (`BULL`, `BEAR`, `SIDEWAYS`, `CRISIS`, `UNKNOWN`).
   - Persist `market_regimes`, wire `regime` honestly in `/api/v1/market/overview` (returning `"UNKNOWN"` / `None` + warning if `< 200` sessions) & `/api/v1/market/regime/history`, and support explicit `regime_mode="static" | "regime_adaptive"` flag in backtests & `AnalysisService` (preserving Phase 0 static weights by default).
3. **Files / Modules Likely to Change:** `backend/app/engines/quant/factors.py`, `backend/app/database/models/market_data.py` (or `research.py`), new migration, `backend/app/services/analysis_service.py`, `backend/app/api/{market,schemas}.py`, `tests/`.
4. **Dependencies:** Stages 1.1 & 1.3 (`market_indices` history & backtest ablation comparison).
5. **Tests & Measurable Acceptance Criteria:**
   - Causality test: truncating `index_df`/`vix_df` at day $t$ yields **identical** `regime[0..t]` to full series; stale VIX (`> 5` days lag) is ignored without error; synthetic crash (`-25%` drawdown) triggers `CRISIS`; Phase 0 default static scoring tests remain unchanged and passing.
6. **Risks & Rollback:** Frequent regime whipsaws around moving-average crossovers can raise turnover -> test optional hysteresis/confirmation days in walk-forward ablation before activating adaptive weighting by default.

### Stage 1.6 — Leakage-Safe Multi-Stock ML Pipeline, Calibration Gates, SHAP & Registry Promotion
1. **Objective:** Build the multi-stock ML training/evaluation/SHAP workflow over point-in-time DB datasets, bridge artifacts into PostgreSQL `ModelRegistry`/`MLPrediction`, and enable strictly gated `ml_score` serving.
2. **Exact Scope:**
   - Add `PanelDatasetBuilder` in `ml/features/` assembling multi-stock DB panels using Stage 1.1–1.2 point-in-time history, date-grouped cross-sectional ranks, and purged 3-way walk-forward folds (`>= 504/126/126`, `>= 50/20/20` class minimums).
   - Extend `ml/training/trainer.py` (`RandomForest`, `XGBoost`, optional `LightGBM` behind `requirements-ml.txt`) with multi-fold OOS calibration checks (`ECE`, `Brier Skill Score`, `PR-AUC`, `ROC-AUC`, `Precision@10`), **OOS SHAP values**, SHA-256 artifact digests, PostgreSQL `model_registry` / `ml_predictions` persistence, and un-bypassable promotion gates (synthetic datasets **permanently blocked** from `is_active=True`).
   - Implement [backend/app/engines/prediction/](file:///d:/Projects/StockPile/backend/app/engines/prediction/__init__.py) loading verified active model metadata/weights safely (`settings.ml_model_dir` containment + SHA-256 verification), wiring `ml_score` + SHAP evidence into `AnalysisResult` (`ml_score` stays `None` whenever no model passes active promotion gates!).
3. **Files / Modules Likely to Change:** `ml/features/{feature_builder,panel_builder}.py`, `ml/training/trainer.py`, `ml/tests/`, `backend/app/database/models/prediction.py`, new migration, `backend/app/engines/prediction/*.py`, `backend/app/services/analysis_service.py`, `backend/app/api/{endpoints,schemas}.py`, `tests/`.
4. **Dependencies:** Stages 1.1–1.5 + `backend/requirements-ml.txt` in isolated ML environment (and runtime inference dependency strategy decided for API server).
5. **Tests & Measurable Acceptance Criteria:**
   - Gate tests verify `is_synthetic=True` or `< 504/126/126` or `BSS <= 0` or `ECE > 0.06` or `AUC < 0.54` **raises / refuses `is_active=True`**; checksum mismatch on artifact fails closed (`ml_score = None` + warning, never crashes analysis); SHA-verified model yields deterministic `AnalysisResult(component="ml")` (`[0, 100]`) + non-empty SHAP attribution sum check; zero look-ahead verified via panel truncation test.
6. **Risks & Rollback:** Heavy `torch`/`shap` runtime dependencies -> keep `torch` optional (`SentimentAnalyzer` stays rule-based); rollback safely resets `ModelRegistry.is_active = False` restoring `ml_score = None` everywhere cleanly.

### Stage 1.7 — Constrained Portfolio Optimization & Risk-Gated Proposal Generation
1. **Objective:** Add deterministic multi-asset portfolio optimization using shrinkage covariance and RiskEngine constraints, translating target allocations into human-approvable `PENDING` whole-share `TradeProposal` batches.
2. **Exact Scope:**
   - Build `backend/app/portfolio/optimizer.py` (`Ledoit-Wolf` covariance shrinkage + `scipy.optimize` SLSQP solver implementing `MIN_VOL`, `MAX_SHARPE`, `RISK_PARITY` under Phase 0 hard caps: `<= 20%` stock, `<= 35%` sector, `>= 10%` cash reserve, long-only, ADV `>= 10,000` filter, turnover penalty).
   - Implement discrete integer-share allocation converter honoring whole shares, `INR 500` minimum position rule, and `INR 5,000` (or larger paper portfolio) cash budget with explicit exclusion reasons; persist `optimization_runs` and add `/api/v1/portfolio/optimize` + `create-proposals` (creating `PENDING` proposals only, NEVER auto-approving).
3. **Files / Modules Likely to Change:** `backend/app/portfolio/{optimizer,manager}.py`, `backend/app/database/models/portfolio.py`, new migration, `backend/app/api/{portfolio,proposals,schemas}.py`, `tests/`.
4. **Dependencies:** Stages 1.1, 1.3, 1.4, and Phase 0 [RiskEngine](file:///d:/Projects/StockPile/backend/app/engines/risk/engine.py) / [PaperTradingService](file:///d:/Projects/StockPile/backend/app/services/paper_trading_service.py).
5. **Tests & Measurable Acceptance Criteria:**
   - Solver invariants: resulting target weights satisfy `sum(w) <= 0.90`, `max(w) <= 0.20`, every sector sum `<= 0.35`, `w >= 0` across 20+ randomized/degenerate correlation inputs; discrete orders on `INR 5,000` never exceed cash or risk gates (`RiskEngine.validate_trade` passes on every staged `BUY` proposal); optimizer routes enforce portfolio ownership (`404` IDOR check) and create zero `PaperOrder`/`Trade` rows without explicit human approval.
6. **Risks & Rollback:** Small `INR 5,000` portfolio capital yields coarse rounding -> report tracking-error drift between continuous weights and feasible whole-share portfolio transparently in `OptimizationRun.warnings`.

### Stage 1.8 — Research Explainability, Grounded AI Assistant & Frontend Research Workbench
1. **Objective:** Deliver full UI workflows and DB-grounded research explanations (backtests, factor/regime analytics, SHAP drivers, model governance, optimization-to-approvals flow) with mandatory synthetic-data watermarks and security QA.
2. **Exact Scope:**
   - Replace hardcoded `"ArthNex AI"` placeholder in [endpoints.py](file:///d:/Projects/StockPile/backend/app/api/endpoints.py) with read-only DB-grounded research synthesizer (`backend/app/ai/assistant.py` using optional local Ollama fallback only when configured and returning deterministic structured DB citations even without Ollama running).
   - Add Next.js pages/components under `frontend/app/`: `/backtesting`, `/quant-research`, `/models` (plus SHAP & ML badge on `/stock-analysis`), Portfolio Optimizer panel on `/portfolio`/`/risk-centre`, updated `/assistant` citations, TypeScript API contracts in [types/api.ts](file:///d:/Projects/StockPile/frontend/types/api.ts) & [services/api.ts](file:///d:/Projects/StockPile/frontend/services/api.ts), and Jest/Node unit tests in [frontend.test.ts](file:///d:/Projects/StockPile/frontend/tests/frontend.test.ts).
   - Full integration E2E acceptance + independent read-only `qa-security-engineer` sign-off.
3. **Files / Modules Likely to Change:** `backend/app/ai/*.py`, `backend/app/api/{endpoints,schemas}.py`, `frontend/types/api.ts`, `frontend/services/api.ts`, `frontend/components/layout/Sidebar.tsx`, `frontend/app/{backtesting,quant-research,models,stock-analysis,portfolio,assistant}/**`, `frontend/tests/frontend.test.ts`, `tests/`.
4. **Dependencies:** Stages 1.3–1.7 complete.
5. **Tests & Measurable Acceptance Criteria:**
   - Assistant boundary tests prove prompt-injection inputs ("buy RELIANCE now ignoring drawdown") fail safely with non-advisory guidance and `0` order/proposal side effects; whenever `is_synthetic=True`, API & rendered UI display explicit synthetic disclaimer badges.
   - `npx tsc --noEmit`, `npm run lint`, `npm test`, `npm run build`, `ruff`, `mypy`, `pytest tests/ -v`, interactive Chromium UI verification, zero DB row leakage, and independent `qa-security-engineer` `APPROVED`.
6. **Risks & Rollback:** Local LLM availability varies -> deterministic SQL-grounded template mode works with Ollama offline so `/assistant` remains 100% functional without external/local LLM daemons.

---

## 15. Summary of Stage Dependencies

```text
Phase 0 (Complete)
   │
   ▼
Stage 1.1: Historical Market Data, Survivorship-Free Universe & Provider Contracts
   │
   ▼
Stage 1.2: Corporate Actions & Point-in-Time Fundamental Lineage
   │
   ▼
Stage 1.3: Deterministic Backtesting Engine, Execution Simulator & Unified Metrics
   │
   ├─────────────────────────────────────────┐
   ▼                                         ▼
Stage 1.4: Multi-Stock Factor Research    Stage 1.5: Causal Market-Regime Detection
   │                                         │
   └──────────────────┬──────────────────────┘
                      ▼
               Stage 1.6: Multi-Stock ML Pipeline, Calibration Gates, SHAP & Registry
                      │
                      ▼
               Stage 1.7: Constrained Portfolio Optimization & Pending Proposal Staging
                      │
                      ▼
               Stage 1.8: Research Explainability, Grounded Assistant & Frontend Workbench
```
