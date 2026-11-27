# StockPile — Financial Methodology

All quantitative logic is deterministic Python/NumPy/Pandas code. No LLM generates numeric scores or financial metrics.

## 1. Composite Decision Formula (`backend/app/engines/scoring/engine.py`)

$$S = 0.30 F + 0.25 T + 0.20 M + 0.10 N + 0.15 Q$$

- $F$: Fundamental Score (`0–100`), $T$: Technical Score (`0–100`), $M$: ML Outperformance Score (`0–100`), $N$: News Sentiment Score (`0–100`), $Q$: Quality / Risk Suitability (`0–100`).
- Inputs are validated as finite values in `[0, 100]` (invalid/`NaN` scores are excluded with warnings rather than falling through).
- Missing engine scores (`None`) renormalize across available engines **only** when `effective_weight >= 0.50` and `scores_available >= 2` (preventing a single low-weight signal from issuing `STRONG_BUY`).
- **Thresholds:** `80–100` `STRONG_BUY`, `65–79` `BUY`, `45–64` `HOLD`, `25–44` `WATCH`, `0–24` `AVOID`.
- **Overrides (Non-Short-Circuiting):** All applicable vetoes are collected: tradability vetoes (`is_suspended`, `not liquidity_ok`) force `AVOID`; epistemic vetoes (`has_stale_data`, `data_coverage < 0.30`, insufficient effective weight/engines) force `INSUFFICIENT_EVIDENCE`; `governance_warning` caps $S \le 60$.

## 2. Fundamental Engine (`backend/app/engines/fundamental/engine.py`)

- **Dimension Weights:** Growth `20%` (Revenue/EPS CAGR computed across sorted annual periods via `period_end_date` or `fiscal_year`), Profitability `25%` (ROE, ROCE, operating margin vs `SECTOR_BENCHMARKS`), Valuation `20%` (peer-relative percentile rank when `>= 3` valid peers exist, else P/E, P/B, EV/EBITDA vs sector), Cash Flow `15%` (FCF/OCF quality), Quality `20%` (Piotroski, Altman Z'', promoter pledge penalty `>20%`).
- **Missing-Evidence Discipline:** Dimensions without primary inputs return `None` (never neutral `50`). Renormalization requires `metrics_available >= 5` of `14` expected snapshot metrics and active dimension weight `>= 0.40`; otherwise `insufficient_evidence = True`.
- **Piotroski F-Score (0–9, `piotroski_f_score_detailed`):** Tracks `raw_score`, `evaluable_criteria` (0–9), `missing_criteria`, `proxies_used`, and `normalized_score_0_100` (`None` if `< 5` evaluable criteria, distinguishing empty data from genuine `0/9`). No unconditional dilution bonus and no missing-to-zero coercions. Canonical ratios (`roa`, `operating_cash_flow`, `lt_debt_to_assets`, `gross_margin`, `asset_turnover`, `shares_outstanding`) fall back to documented proxies (`roe`, `free_cash_flow`, `debt_to_equity`, `operating_margin`) only with explicit disclosure; `F9` (`asset_turnover`) requires `total_assets` or `asset_turnover` in both periods.
- **Adapted Altman Z''-Score:**
  $$Z'' = 6.56 X_1 + 3.26 X_2 + 6.72 X_3 + 1.05 X_4$$
  ($X_1 = \text{WC}/\text{TA}$, $X_2 = \text{RE}/\text{TA}$, $X_3 = \text{EBIT}/\text{TA}$, $X_4 = \text{Equity}/\text{Liabilities}$; Safe `>2.6`, Grey `1.1–2.6`, Distress `<1.1`). Excluded (`None` + warning) for Financial Services/Banking/NBFCs and whenever core balance-sheet inputs or `total_liabilities > 0` are missing.

## 3. Technical Engine (`backend/app/engines/technical/engine.py`, `scorer.py`)

- **Indicators:** Wilder-smoothed `RSI(14)` (`50.0` when flat, `100.0` on pure gains after warmup), `ATR(14)`, `ADX(14)` (`+DI`, `-DI`); `MACD(12, 26, 9)`; `SMA(20, 50, 200)`; `EMA(9, 21)`; `Bollinger Bands(20, 2.0)` (`%B`, bandwidth); 52-week high/low proximity (`min_periods=252`); cumulative `VWAP`; `OBV`; `Relative Volume(20)`; `Supertrend(10, 3.0)` with NaN warmup, clamped final upper/lower bands, and explicit `prev_dir` transitions; causal `Ichimoku(9, 26, 52)` (`chikou_bullish` without future shift); date-aligned `Relative Strength(20)` vs Nifty 50.
- **Composite Technical Score:** Trend `25%` + Momentum `25%` + Directional Volume `20%` + Volatility `15%` + Support/Resistance `15%` (`>= 50` sessions required; `< 200`-bar runs fall back to 20/50 SMA without false 200-SMA claims). Rules are shared with `TechnicalScorer`.

## 4. Quantitative Factor Model & Regime (`backend/app/engines/quant/factors.py`)

- **Multi-Factor Score:** Cross-sectional percentile ranks (`>= 2` valid stocks required) across Value (`25%`: $1/\text{PB}, 1/\text{PE}, \text{FCF}/\text{MCap}$), Momentum (`25%`: compounded $(1+R_{12m})/(1+R_{1m}) - 1$), Quality (`25%`: ranked ROE, ROCE, OM, Piotroski), Low Volatility (`15%`: $1/\sigma_{60\text{d}}$), Size (`10%`: $1/\text{MCap}$). Renormalizes over finite factors only when row coverage `>= 0.50` (never imputing `0.5`).
- **Momentum & Mean Reversion:** `MomentumStrategy.cross_sectional_momentum` requires explicit `input_type`, `len >= lookback > skip_recent + 1`, and ranks `1.0 = strongest`. `MeanReversionAnalyzer.half_life` uses intercept OLS on $\ln(P_t)$ restricted to stationary domain $-1 < \beta < 0$ ($-\ln(2)/\ln(1+\beta)$).
- **Market Regime (`MarketRegime.detect`):** Uses Nifty 50 ($\ge 200$ bars, valid `SMA50`/`SMA200`) and non-stale India VIX (`<= 5` days lag) (`CRISIS`, `BULL`, `BEAR`, `SIDEWAYS`) to adapt engine weights.

## 5. Portfolio Risk & Indian Execution Costs (`backend/app/engines/risk/engine.py`, `backend/app/portfolio/manager.py`)

- **Portfolio Risk (`RiskEngine.compute_portfolio_risk`):** Aligns weights ($w_i = V_i / V_{\text{total}}$) strictly by `instrument_id` against `returns_df` columns, preserves explicit `cash_balance` (even on empty holdings), and explicitly models uninvested cash at an assumed `0%` yield when cash interest is unavailable. Computes annualized volatility ($\text{ddof}=1$), historical 95%/99% VaR and 95% CVaR ($T \ge 20$), Sharpe ($r_f = 6\%$), full-sample LPM2 Sortino ($\sqrt{\frac{1}{T}\sum \min(0, e_t)^2}$), $W_0 = 1.0$-anchored drawdown, and Nifty 50 Beta.
- **Statutory & Broker Cost Model (`IndianTradingCosts`):** Brokerage configurable (`0` in `PaperBroker`), STT `0.1%` sell side, Exchange Txn `0.00345%`, SEBI Fee `0.0001%`, GST `18%` of `(brokerage + exchange_charges + sebi_fee)`, Stamp Duty `0.015%` buy side, simulated slippage `0.05%`.

## 6. ML Target, Validation & Sample Gates (`ml/`)

- **Target (`TargetBuilder`):** Excess return over Nifty 50 across `horizon = 20` sessions net of `cost_threshold = 0.005`, supporting explicit `next_open` (`open.shift(-1)` to `close.shift(-horizon)`) or opt-in `close` entry while preserving `NaN` on interior gaps and trailing rows.
- **Validation (`DatasetBuilder` & `ModelTrainer`):** Purged chronological `60/20/20` splits (`purge_window >= horizon` between `train->val` and `val->test`, grouped by trading date) and 3-way purged `walk_forward_train_val_test_splits`. `CalibratedClassifierCV` (`FrozenEstimator` with `sigmoid` when `val < 200`, `isotonic` when `val >= 200`) and XGBoost `eval_set` fit strictly on `val_df`—never `test_df`.
- **Engineering & Production Gates:** Active features selected from `train_df` (`>= 50%` coverage). Engineering diagnostic runs require `>= 60/30/30` rows and `>= 5` per class (`status="diagnostic_only"`, `is_production_valid=False`, blocked from active promotion). Production validity requires `>= 504/126/126` rows and `>= 50/20/20` per class, plus multi-fold walk-forward stability and backtest evidence before any live research use.
