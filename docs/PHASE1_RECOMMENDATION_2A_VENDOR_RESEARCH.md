# StockPile — Phase 1 Recommendation 2A Report
## Indian Market-Data Vendor, Licensing & Commercial Feasibility Analysis (`NSE` & `BSE`)

**Date:** 2026-12-02 (IST) | **Status:** **COMPLETE (Research Only)** — *See [PHASE1_RECOMMENDATION_2A_CORRECTION_ADDENDUM.md](./PHASE1_RECOMMENDATION_2A_CORRECTION_ADDENDUM.md) for subsequent legal/tariff refinements and [PHASE1_RECOMMENDATION_2A_DEPLOYMENT_STRATEGY_MEMO.md](./PHASE1_RECOMMENDATION_2A_DEPLOYMENT_STRATEGY_MEMO.md) for closure baseline.*  
**Mode & Scope:** Strictly read-only vendor, licensing, technical-fit, and commercial feasibility research. Zero repository files, configs, dependencies, vendor accounts, or databases were modified or contacted.

---

## 1. Compatibility Assessment with StockPile's Existing Architecture

Direct inspection of StockPile's Phase 1 contracts ([base.py](../backend/app/data/providers/base.py), [local_csv.py](../backend/app/data/providers/local_csv.py), [csv_loader.py](../backend/app/data/ingestion/csv_loader.py), [fundamental_loader.py](../backend/app/data/ingestion/fundamental_loader.py), [batches.py](../backend/app/data/ingestion/batches.py), [market_data.py](../backend/app/database/models/market_data.py), [instrument.py](../backend/app/database/models/instrument.py), [fundamental.py](../backend/app/database/models/fundamental.py), [analysis.py](../backend/app/database/models/analysis.py)) imposes **7 strict ingestion requirements** on any candidate vendor:

1. **Canonical Identifiers & Lifecycle:** Requires 12-character ISO 6166 **ISIN** + exchange (`NSE`/`BSE`) + segment (`EQ`, etc.) plus `ListingStatus` (`ACTIVE`, `DELISTED`, `SUSPENDED`, `MERGED`), `listed_date`, and `delisted_date` (supporting survivorship-free historical queries via [universe.py](../backend/app/data/ingestion/universe.py)).
2. **Raw Unadjusted OHLCV + Indian Liquidity Fields:** `MarketPrice` stores **unadjusted** `Decimal` OHLCV alongside optional `turnover_inr`, `deliverable_pct` (`[0, 100]`), `upper_circuit`, `lower_circuit`, and `is_suspended`. Pre-adjusted prices *only* without raw OHLCV break `BacktestEngine` (`T+1` split replay) and `adjust_ohlcv_as_of`.
3. **Explicit Corporate Actions (`SPLIT`, `BONUS`, `DIVIDEND`, `RIGHTS`, `MERGER`, `SYMBOL_CHANGE`):** `CorporateAction` expects `ex_date`, optional `record_date >= ex_date`, exact `Decimal` ratios (`ratio_numerator`, `ratio_denominator` for splits/bonuses), positive `cash_amount` for dividends, and `notes` for `SYMBOL_CHANGE`.
4. **Half-Open Index Constituents & `PRI` vs `TRI`:** `IndexConstituent` enforces non-overlapping PostgreSQL GiST intervals `[effective_from, effective_to)` with `Decimal` weights (`[0, 100]`). `MarketIndex` requires positive OHLC (close-only `INDIA_VIX` or `TRI` feeds require `open=high=low=close` normalization prior to insert, and distinguishing `PRI` vs `TRI` requires explicit feed tagging or WS1's `return_type` schema addition).
5. **Point-in-Time Revision Fundamentals (`published_at`, Consolidation Track, INR Units):** `Fundamental` uniquely keys `(instrument_id, fiscal_year, fiscal_quarter, filing_revision, is_consolidated)` (`NULLS NOT DISTINCT`), enforces `published_at >= period_end_date` in IST, separates `is_consolidated=True/False`, preserves `is_restated` without overwriting prior revisions, and requires timezone-aware `published_at` (`< 15:30 IST` cutoff) plus **normalized `INR` units** (`validate_inr_monetary_unit` rejects Lakhs/Crores/USD).
6. **Historical Shares & INR Market Cap:** `MarketCapHistory` requires dated `(trading_date, shares_outstanding, market_cap_inr)` without backward share-count backfill.
7. **Provenance & SHA-256 Batch Accounting:** `IngestionBatch` enforces `(dataset_type, source, checksum_sha256)` idempotency and biconditional `provenance_tier` (`synthetic` | `local_unverified` | `official_feed`), while `LocalCSVDataProvider` implements all 6 Stage 1.1–1.2 provider ABCs. Any batch CSV/SFTP vendor maps into `LocalCSVDataProvider` / `csv_loader.py` at `local_unverified` until exchange authorization justifies `official_feed`. `NewsEvent` exists with `0` current writers.

---

## 2. Direct Exchange & Index Licensing Analysis (`NSE` & `BSE`)

### 2.1 NSE India (`NSE Data & Analytics Limited` / `NSE Indices Limited`)
- **Official Channels:** `nseindia.com` (*NSE Data & Analytics Limited*, formerly DotEx International Ltd.) for market/corporate/historical data; `niftyindices.com` (*NSE Indices Limited*, formerly IISL) for `NIFTY` PRI/TRI and historical constituent weights.
- **Product & Coverage:** EOD Bhavcopy/summary, EOD 20-deep CSVs, Historical Trade & Order/Trade logs, real-time/delayed L1–L3 & TBT feeds, EOD Corporate Data (actions, disclosures, SEBI LODR XBRL/PDFs), and `NSE Indices` `PRI`/`TRI`/constituent weights.
- **Verified Licensing & Compliance Terms:**
  - `nseindia.com` Website Terms of Use **explicitly prohibit** *"any systematic or automated data collection activities (including scraping, data mining, data extraction and data harvesting)"* without express written consent.
  - **Display vs. Non-Display vs. Derived Data:** Automated quantitative analytics, risk models, portfolio valuation, and derived-metric computation fall under NSE's **Policy for Non-Display Usage of Market Data**, which explicitly defines Market Data to include real-time, delayed, snapshot, and **End of Day** data. Creating custom indices or redistributing derived metrics externally requires explicit NSE Data / NSE Indices commercial agreements.
- **Indicative Public Domestic Tariffs (`nseindia.com`, excl. GST — see Addendum Section 3 for effective-date & reconfirmation table):**
  - *EOD Data (`CM` / `F&O` per site/medium):* `INR 1,00,000/yr` (w.e.f. April 1, 2026; prior April 1, 2025: `INR 90,000/yr`).
  - *Website / App EOD Display (`CM` & `F&O`):* `INR 1,10,000/yr` per medium; *15-min Delayed Website:* `INR 90,000/yr` per medium.
  - *EOD Corporate Data:* `INR 5,00,000/yr` per site; *Historical Trade Data (`CM`):* `INR 1,10,000/yr`; *Order & Trade Logs (`CM`):* `INR 12,50,000/yr` (single site) / `INR 31,30,000/yr` (global).
  - *Non-Display Enterprise (`w.e.f. April 1, 2026`):* CM L1 `INR 23,90,000/yr`, L2 `32,90,000/yr`, L3 `34,50,000/yr`, TBT `51,90,000/yr`, Index Feed `4,60,000/yr` (`25%` rule on lower concurrent levels).
  - *NSE Indices:* No public flat-rate card; custom-quoted via `indices@nse.co.in`.

### 2.2 BSE India (`BSE Information Products` / `BSE Self Data Feed` / `BSE Index Services Pvt. Ltd.`)
- **Official Channels:** `bseindia.com`, `marketdata.bseindia.com` (*BSE Self Data Feed* online KYC/contracting portal), and `bseindices.com` (*BSE Index Services Pvt. Ltd.*, formerly *Asia Index Pvt. Ltd.*, now a wholly owned BSE subsidiary).
- **Product & Coverage:** Level 1–3 market feeds, Bhavcopies, historical archives, **Corporate Data API** (~4,650+ listed companies: Corporate Announcements, SEBI LODR **XBRL** financial results & governance filings, corporate actions, shareholding, insider trading, voting), and `SENSEX` / BSE `PRI` & `TRI` indices.
- **Indicative Public Domestic Tariffs (`bseindia.com` Information Products Domestic Tariff Sheet, Feb 2025, excl. GST):**
  - *Website Display (Equity & Indices):* 5-min snapshot/delayed `INR 17,00,000/yr`; 15-min delayed `INR 5,00,000/yr`.
  - *Mobile App Display (5-min delayed):* `INR 10,00,000/yr`.
  - *Localized/Member/TV display tiers:* `INR 50,000 – INR 8,00,000+/yr`.
  - *Corporate Data / XBRL API, Self Data Feed, Historical Archives & BSE Index Services:* Quote-only via `marketdata.bseindia.com` / `datafeed.sales@bseindia.com` / `bseindex@bseindia.com`.

---

## 3. Third-Party Vendors & Disqualified Retail Channels

### 3.1 Indian Institutional & B2B Vendors
1. **CMIE — `ProwessIQ` / `Prowessdx` (`cmie.com`):** Tracks listed and unlisted Indian corporates back to **1989–1990**, explicitly **survivorship-bias-free**, with reproducible `Prowessdx` vintage flat-file extracts. Strictly institutional/research/commercial licensing; raw data redistribution is banned and no open commercial rate card is published (ineligible for commercial SaaS external display).
2. **Accord Fintech — `Ace Equity` / `ACE Datafeed` (`accordfintech.com`):** Covers ~40,000 Indian companies (~7,000 listed, ~33,000 unlisted), **1,750+ financial fields** across **14 industry-specific Ind-AS formats**, and *Verification of Source (VOS)* links via desktop/web `ACE Equity Nxt` or `ACE Datafeed (FTP/API)`. Quote-only B2B licensing; `aceequitynxt.com` Terms restrict `ACE Equity Nxt` strictly to internal use (requiring separate written verification for `ACE Datafeed` external SaaS rights).
3. **CMOTS Internet Technologies (`cmots.com`, `apidatafeed.com`):** Claims official empanelment with **BSE, NSE, MCX, NCDEX**. Provides REST/JSON/XML/CSV endpoints (`GetFinancialResults`, `GetCorporateAnnouncements`, `GetCorporateActions`, `GetSHPItems`, news feeds, 740–1,500 fields, delayed 5-min BSE / 15-min NSE). Quote-only B2B annual licensing; permits exhibition on approved client websites with `"Data Powered by C-MOTS INFOTECH"` attribution while billing exchange statutory fees separately.
4. **Capitaline (`capitaline.com`):** 1,500+ datapoints across listed/unlisted Indian companies (`10–15+` years), `Capitaline AWS` / `Alpha` delivery. Quote-only; standard Terms restrict usage strictly to internal workflows and ban third-party advisory/research services.
5. **FinEdge API (`finedgeapi.com`):** Public pricing (`Basic` Free Forever sample tickers, `Individual` `INR 2,000/mo` quarterly, `Professional` `INR 5,000/mo` annual, `Enterprise` starts `INR 50,000/mo`; `300 calls/min`). Covers Ind-AS statements, ratios, CAs, prices, shareholding. Exchange authorization/empanelment, delisted depth, and PIT `published_at` require written confirmation.

### 3.2 Real-Time Vendors & Non-Compliant Retail/Consumer Channels
- **TrueData (`truedata.in`) & Global Datafeeds (`globaldatafeeds.in`):** Official NSE/BSE/MCX authorized tick/intraday/EOD feed vendors (`TrueData` plugin tiers from ~`INR 1,699/mo`; APIs quote-only). Strictly internal/personal/proprietary trading only—external SaaS redistribution prohibited without exchange-backed enterprise licensing, and both lack multi-year Ind-AS fundamentals and survivorship-free delisted histories.
- **Retail Broker APIs (`Zerodha Kite Connect`, `DhanHQ`, `Upstox API`):** **Disqualified** for commercial or multi-user StockPile use. Terms explicitly prohibit displaying, streaming, or sharing market data on public websites, apps, educational platforms, or paper-trading/backtesting SaaS tools.
- **Consumer Screeners (`Screener.in`, `Tickertape`, `Trendlyne`):** **Disqualified** for automated scraping/redistribution under platform ToS.

### 3.3 Global Institutional & Developer Platforms
- **S&P Global (`Capital IQ`), `FactSet`, `LSEG`, `Bloomberg (Data License / B-PIPE)`, `Morningstar Direct Web Services`:** Full global + Indian survivorship-free/PIT coverage and Reuters/exchange data, but custom institutional pricing (multi-tens-of-thousands USD/yr + exchange EID pass-throughs) exceeds early-stage budgets.
- **Dow Jones Factiva (`dowjones.com`):** Deep multi-decade Indian news archives (*Economic Times, Mint, Business Standard, NDTV*) via Snapshots/Streams/RAG APIs; quote-only enterprise tier relevant only for future `NewsEvent`/NLP phases.
- **EODHD (`eodhd.com`):** Personal plans (`$19.99–$99.99/mo`) ban commercial/company use; `Commercial Internal` = `$399/mo` (`$3,990/yr`); `Commercial Enterprise` = `$2,499/mo` (`$24,990/yr`). Supports `.NSE`/`.BSE` and `delisted=1`, but mixes Consolidated/Standalone Indian templates, has sparse historical fundamentals on older delisted Indian small-caps, and lacks explicit `published_at` timestamps or official exchange certification.
- **Twelve Data / FMP / Alpha Vantage:** Unsuitable for StockPile's Indian equity core due to EOD/international coverage limits, silent deprecation risk, missing survivorship-free delisted/SEBI XBRL PIT data, and external redistribution bans.

---

## 4. Core Due-Diligence Matrices & Unknowns

*(Detailed cost decomposition, tariff freshness isolation, vendor evidence quality verification, and the final shortlist/2B gates are documented in [PHASE1_RECOMMENDATION_2A_CORRECTION_ADDENDUM.md](./PHASE1_RECOMMENDATION_2A_CORRECTION_ADDENDUM.md) and synthesized into the Strategy C Hybrid roadmap in [PHASE1_RECOMMENDATION_2A_DEPLOYMENT_STRATEGY_MEMO.md](./PHASE1_RECOMMENDATION_2A_DEPLOYMENT_STRATEGY_MEMO.md).)*

### Mandatory Vendor Due-Diligence Questions
1. Are **delisted, suspended, and merged** NSE/BSE issuers preserved across historical price, corporate-action, market-cap, and fundamental records (`ISIN`, `listed_date`, `delisted_date`, `SYMBOL_CHANGE`)?
2. Are daily equity prices provided **raw/unadjusted** alongside explicit `SPLIT`, `BONUS`, `DIVIDEND`, `RIGHTS`, and `MERGER` ratios (`ex_date`/`record_date`), `turnover_inr`, `deliverable_pct`, and circuit bands?
3. Does every quarterly/annual statement include timezone-aware original **`published_at`** (`HH:MM IST`), isolated **`is_consolidated` vs `standalone`** tracks, **immutable `filing_revision` / restatement history**, and normalized **INR** units?
4. Do index datasets supply both **`PRI` and `TRI`** series plus historical `[effective_from, effective_to)` constituent weights?
5. What exact PostgreSQL caching, **Non-Display Usage**, **Derived Data**, and external SaaS display permissions apply, and which NSE/BSE/Index pass-through fees are included vs billed separately?

---

## 5. Sources Consulted

- **Exchanges & Indices:** `https://www.nseindia.com` (`market-data-products-tariff`, `exchange-communication-paid-end-of-the-day-historical-data`, Policy for Non-Display Usage, Terms of Use), `https://www.niftyindices.com`, `https://www.bseindia.com` (Information Products Domestic Tariff Sheet Feb 2025, Market Data Products), `https://marketdata.bseindia.com`, `https://www.bseindices.com`.
- **Vendors & Global Platforms:** `https://www.cmie.com` (`prowessiq.cmie.com`, `prowessdx.cmie.com`), `https://www.accordfintech.com` (`aceequitynxt.com`), `cmots.com`, `apidatafeed.com`, `capitaline.com`, `finedgeapi.com`, `eodhd.com`, `truedata.in`, `globaldatafeeds.in`, `upstox.com`, `kite.trade`, `dhanhq.co`, `screener.in`, `tickertape.in`, `trendlyne.com`, `spglobal.com`, `lseg.com`, `bloomberg.com`, `morningstar.com`, `dowjones.com`, `twelvedata.com`, `financialmodelingprep.com`.
