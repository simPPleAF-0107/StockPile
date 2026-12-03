# StockPile — Phase 1 Recommendation 2A Correction Addendum
## Licensing Classification, Tariff Freshness, Vendor Evidence & Cost Reassessment

**Date:** 2026-12-02 (IST) | **Mode:** Strictly Read-Only Research Addendum *(zero vendor contact, procurement, integration, code/config edits, DB writes, or git changes)*  
**Purpose:** Correct and tighten [PHASE1_RECOMMENDATION_2A_VENDOR_RESEARCH.md](./PHASE1_RECOMMENDATION_2A_VENDOR_RESEARCH.md) across NSE Non-Display exposure, CMIE eligibility, tariff publication dates and category isolation, decomposed cost scenarios, vendor evidence verification, and minimum prerequisites for authorizing Recommendation 2B.

---

## 1. NSE Non-Display Classification & Written Confirmation Questions

### 1.1 Policy Scope Reassessment (`Policy for Non-Display Usage of Market Data`)
Verified excerpts from NSE Data & Analytics Limited's **Policy for Non-Display Usage of Market Data** (`nseindia.com`, verified 2026-12-02) establish two critical legal boundaries:

1. **Market Data Explicitly Covers EOD & Delayed Feeds:**  
   > *"Market Data shall mean all the data disseminated by NSE Data & Analytics Limited including but not limited to real time data, delayed data, snapshot data, **End of Day data** pertaining to Capital Market Segment, Futures & Options Segment, Currency Derivative segment, Wholesale Debt Market segment, Indices etc."*
2. **Automated Calculation & Derived-Data Scope:**  
   Non-Display Usage explicitly covers consuming market data in automated systems/algorithms without GUI display for **portfolio valuation, risk management, fund administration, automated order/quote generation, and internal analysis utilizing "Derived Data"** (any value computed or synthesized from NSE Market Data), and separately restricts creating indices without an NSE Indices license.

### 1.2 Why StockPile Potentially Triggers Non-Display / Derived-Data Exposure
Even on daily EOD bars, StockPile's verified architecture executes non-display automated workflows directly matching NSE's policy terminology:
- **Quantitative Factor & Regime Engines (`Stage 1.4`):** Automated cross-sectional calculation of `21` factors (`FACTOR_REGISTRY`), rank/z-score normalization, sector neutralization, and HAC statistics without human display.
- **Composite Scoring (`CompositeScorer`) & Backtesting (`Stage 1.3`):** Automated rule evaluation and derived score generation (`0–100`) from historical price/volume series.
- **Portfolio Valuation & Risk Analytics (`RiskEngine`, `PaperTradingService`):** Automated mark-to-market valuation, VaR/CVaR, drawdown tracking, and pre-trade gate checks (`validate_trade`).

> **Legal Restraint:** This report does **not** decide whether NSE classifies internal EOD research/backtesting or `PAPER`-mode evaluation under Paid EOD/Historical tariffs alone or under the full Non-Display Usage schedule. That boundary requires **written confirmation from NSE Data & Analytics**.

### 1.3 Exact Questions Requiring Written Confirmation from NSE Data & Analytics
1. When StockPile ingests **Paid EOD / Historical Data** (rather than real-time/delayed streaming Infofeed), does running EOD quantitative factor research (`Stage 1.4`), historical backtesting (`Stage 1.3`), `RiskEngine` risk metrics, and `PAPER` portfolio valuation trigger the **Non-Display Usage** fixed annual tariff (`INR 23,90,000/yr` CM Level 1 effective 2026-04-01), or is non-streaming EOD internal research covered solely under EOD/Historical Data schedules?
2. Does displaying StockPile's computed outputs (`CompositeScorer` 0–100 scores, factor ranks, VaR/drawdown) to external web/app users constitute **Derived Data** requiring a separate commercial derived-data or Non-Display license even when raw NSE quotes are delayed or EOD-only?
3. If StockPile acquires NSE EOD/delayed data through an **empanelled vendor** (e.g., CMOTS, Accord, Capitaline), are Non-Display and Derived-Data declarations/fees waived, bundled, or billed separately by NSE to StockPile?
4. Do any startup, academic, or pre-revenue research exemptions apply while `TRADING_MODE=PAPER` (`INR 5,000` simulated capital) has zero external paying users?

---

## 2. CMIE Eligibility, Product Distinction & Published Tier Check

### 2.1 `Prowess` / `ProwessIQ` vs. `Prowessdx`
| Product | Delivery & Interface | Primary Intended Audience |
| :--- | :--- | :--- |
| **`ProwessIQ`** (`prowessiq.cmie.com`) | Interactive web query builder, ~125 standard company reports, charting, Excel add-in | Classroom instruction, business/corporate financial analysis, analyst querying |
| **`Prowessdx`** (`prowessdx.cmie.com`) | Bulk delimited text/flat-file extracts with strict reproducible **data vintages** for Python/R/STATA/SPSS | Econometric & statistical batch research (academic campuses and research centers) |

### 2.2 Subscription Categories & Published Rate Verification
- **Subscription Categories:** CMIE segments access across **(1) Educational / Academic Institutions** (universities, IIMs, IITs), **(2) Non-Educational Research Institutions** (independent policy think-tanks, ICSSR-affiliated / economic research bodies), and **(3) Commercial / Corporate Subscribers** (corporations, banks, consultancies, equity research firms).
- **Published Pricing Verification (`cmie.com` / `prowessdx.cmie.com` / `prowessiq.cmie.com`, verified 2026-12-02):** **CMIE does NOT publish an open flat-rate price schedule in INR or USD for `Prowessdx` non-educational research institutions** (nor for `ProwessIQ` commercial accounts). Pricing is issued exclusively via custom institutional quotation (`cmie.com` / `niedb@cmie.com`). *(Third-party university library disclosures showing `~INR 2.5L–4.0L+/yr + 18% GST` reflect academic campus arrangements and cannot be assumed applicable to non-educational research bodies or commercial startups.)*
- **Commercial SaaS Restriction:** Standard CMIE educational and internal-research licenses strictly prohibit external data redistribution. **Never assume** an internal-research subscription permits powering a commercial SaaS product, user-facing database, or external signal distribution.

### 2.3 Eligibility & Permitted-Use Questions CMIE Must Confirm in Writing
1. As a commercial/for-profit fintech software venture (rather than a university or non-profit think-tank), is StockPile **ineligible** for `Prowessdx` non-educational research-institution pricing and restricted solely to **Commercial / Corporate** licensing?
2. Under a Commercial subscription, is StockPile permitted to ingest `Prowessdx` bulk files into an internal PostgreSQL database for multi-factor model validation and internal ML training?
3. Are external SaaS display of derived scores, screening outputs, or normalized metrics derived from CMIE datasets categorically banned unless a separate enterprise redistribution agreement is executed?
4. Do `Prowessdx` vintage records include exact **SEBI LODR filing publication timestamps (`published_at`, `HH:MM IST`)** required by StockPile's `< 15:30 IST` cutoff, or only snapshot/vintage dates?

---

## 3. Exchange Tariff Freshness & Separated Product Categories

Every verified public exchange tariff figure must remain isolated to its exact product category and effective schedule. **Do not** add fees across categories unless StockPile's actual usage triggers them, and **reconfirm every item in writing** prior to budgeting.

| Exchange | Separated Product Category | Verified Domestic Tariff (INR/yr, Excl. GST) | Effective / Publication Date | Primary Source URL | Current Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **NSE Data** | **EOD Data** (CM / F&O per site/medium; CD/WDM `INR 44,000`) | `INR 1,00,000` *(supersedes `INR 90,000` effective 2025-04-01)* | **April 1, 2026** *(prior: Apr 1, 2025)* | `https://www.nseindia.com/products-services/market-data-products-tariff` *(2025 PDF: `.../Other_Market_Data_Products_Tariff_Effective_April_1_2025.pdf`)* | **Reconfirm exact 2026 line items via portal PDF** |
| **NSE Data** | **Website / App EOD Display** (CM & F&O per medium) | `INR 1,10,000` / medium *(WDM `INR 10,000`)* | **Schedule date not explicitly stated in summary** *(paired with `EOD_Data_Tariff.pdf`)* | `https://www.nseindia.com/resources/exchange-communication-paid-end-of-the-day-historical-data` | **Reconfirm against 2026-04-01 PDF** |
| **NSE Data** | **15-Min Delayed Website Display** (CM / F&O per medium) | `INR 90,000` / medium *(CD/WDM `INR 60,000`)* | **Unconfirmed if unchanged under 2026-04-01 schedule** | `https://www.nseindia.com/products-services/market-data-products-tariff` | **Reconfirm written 2026 schedule** |
| **NSE Data** | **EOD Corporate Data** (per site) | `INR 5,00,000` / site | **Pre-2026 / historical PDF summary; exact 2026 status unverified** | `https://www.nseindia.com/resources/exchange-communication-paid-end-of-the-day-historical-data` | **Reconfirm written 2026 schedule** |
| **NSE Data** | **Historical Trade Data** (CM, single site) | `INR 1,10,000` / site | **Historical PDF summary; exact 2026 status unverified** | `https://www.nseindia.com/resources/exchange-communication-paid-end-of-the-day-historical-data` | **Reconfirm written 2026 schedule** |
| **NSE Data** | **EOD / Historical Order & Trade Logs** (CM) | `INR 12,50,000` (single) / `INR 31,30,000` (global) | **Historical PDF summary; exact 2026 status unverified** | `https://www.nseindia.com/resources/exchange-communication-paid-end-of-the-day-historical-data` | **Reconfirm written 2026 schedule** |
| **NSE Data** | **Non-Display Usage** (Enterprise Single Entity) | CM L1 `INR 23,90,000`; L2 `32,90,000`; L3 `34,50,000`; TBT `51,90,000`; **Index Feed `4,60,000`** *(25% multi-tier rule)* | **April 1, 2026** *(supersedes Apr 1, 2025)* | `https://www.nseindia.com/products-services/market-data-products-tariff` | **Confirm whether EOD triggers L1** |
| **NSE Data** | **Terminal Redistribution** (Real-Time/Delayed Vendors) | Fixed annual + variable per-terminal/user fees | **2026-04-01 / Portal Tariff** | `https://www.nseindia.com/products-services/market-data-products-tariff` | **Only if real-time terminal vending** |
| **NSE Indices** | **Index Data Subscription / Benchmarking / Product License** | **No public rate card (quote-only)** | Verified missing 2026-12-02 | `https://www.niftyindices.com` (`indices@nse.co.in`) | **Written quote required** |
| **BSE Data** | **Open Website Display** (Equity & Indices) | 5-min delayed `INR 17,00,000`; 15-min delayed `INR 5,00,000` | **February 2025** *(Information Products Domestic Tariff Sheet)* | `https://www.bseindia.com` | **Reconfirm any post-Feb 2025 updates** |
| **BSE Data** | **Mobile App Display** (Equity & Indices, 5-min delayed) | `INR 10,00,000` | **February 2025** | `https://www.bseindia.com` | **Reconfirm post-Feb 2025 updates** |
| **BSE Data** | **Member Website / TV / Localized Display** | `INR 50,000 – 8,00,000+` | **February 2025** | `https://www.bseindia.com` | **Reconfirm eligibility** |
| **BSE Data** | **Corporate Data / XBRL API, Self Data Feed & Historical Archives** | **Quote-only post-KYC** | Verified 2026-12-02 | `https://marketdata.bseindia.com` (`datafeed.sales@bseindia.com`) | **Written quote required** |
| **BSE Index** | **BSE Index Services (`SENSEX` `PRI`/`TRI`, Constituents)** | **No public rate card (quote-only)** | Verified 2026-12-02 | `https://www.bseindices.com` (`bseindex@bseindia.com`) | **Written quote required** |

---

## 4. Decomposed Cost Scenarios & Original Estimate Invalidation

Because major Indian vendors (`CMOTS`, `Accord`, `Capitaline`, `CMIE`) and index providers (`NSE Indices`, `BSE Index Services`) publish **no public commercial rate cards**, totals must **not** be fabricated from unknown components. All figures exclude `18%` GST unless noted.

| Scenario | (a) Verified Published Tariff | (b) Vendor Quote Required | (c) Unresolved Exchange / Pass-Through Triggers | (d) Planning Assumption Only | Defensible Verified Floor vs. Unbounded Ceiling |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1. Small Startup / Internal Research MVP (`L2–L3`, Zero External Display)** | • `EODHD Commercial Internal`: **`$3,990/yr`** (`~INR 3.3–3.4L/yr`) *(if global schema suffices—insufficient alone for India PIT)*<br>• OR NSE Direct EOD (`INR 1,00,000/yr`) + Historical Trade (`INR 1,10,000/yr`) = **`INR 2,10,000/yr`** | • `CMOTS` / `Accord` / `Capitaline` / `CMIE` commercial research feed<br>• `BSE Self Data Feed` historical + XBRL API<br>• `NSE Indices` / `BSE Index` EOD `TRI` + constituents | • **NSE Non-Display EOD Ruling:** CM L1 **`INR 23,90,000/yr`** + Index Feed **`INR 4,60,000/yr`** = **`INR 28,50,000/yr`** if triggered<br>• NSE Corporate Data (`INR 5,00,000/yr`) if raw XBRL needed | *Original `INR 4–15L/yr` placeholder assumed internal B2B/EOD access without NSE Non-Display* | **Verified minimum if using `EODHD` alone (`~$3,990/yr`) or raw NSE EOD (`INR 2.1L/yr`) — UNSUFFICIENT for full `L2–L3`. True total CANNOT be bounded until (b) & (c) are quoted.** |
| **2. Growing Commercial Platform (External Users, EOD / Delayed UI)** | • NSE EOD Website (`INR 1,00,000`–`1,10,000/yr`) OR 15-min Delayed Website (`INR 90,000/yr`) *(x2 if mobile app)*<br>• BSE 15-min Website (`INR 5,00,000/yr`) OR 5-min Web+App (`INR 17L + 10L = INR 27,00,000/yr`)<br>• `FinEdge Enterprise`: **starts `INR 6,00,000/yr`** (`INR 50k/mo`)<br>• `EODHD Enterprise`: **`$24,990/yr`** | • `CMOTS` / `Accord` commercial fintech API<br>• `NSE Indices` & `BSE Index Services` commercial display + benchmarking<br>• `BSE Corporate Data API` (if direct) | • **NSE Non-Display + Derived Data:** **`INR 28,50,000/yr`** (`L1 + Index`)<br>• Whether vendor APIs (`CMOTS` / `FinEdge`) bundle or exclude NSE/BSE display & Non-Display pass-throughs | *Original `INR 15–45L/yr` placeholder assumed EOD/15-min display + single B2B API without Non-Display* | **Verified exchange EOD/15-min display alone: `~INR 6L/yr` (EOD/15-min web) up to `INR 28L+/yr` (BSE 5-min web+app + NSE). Total remains UNBOUNDED pending (b) & (c).** |
| **3. Larger Enterprise (Real-Time, Non-Display, Multi-Entity, News/NLP)** | • NSE Non-Display: **`INR 23.90L–84.30L+/yr`** + Index **`INR 4.60L–7.50L/yr`**<br>• NSE Order/Trade logs: **`INR 12.50L–31.30L/yr`**<br>• BSE 5-min/RT Web+App: **`INR 27.00L+/yr`** | • `S&P Capital IQ` / `LSEG` / `FactSet` / `Bloomberg B-PIPE` / `Data License`<br>• `Dow Jones Factiva`<br>• `NSE`/`BSE` real-time per-user variable fees | • Per-user/terminal variable monthly exchange royalties<br>• Multi-entity global scopes & derived index creation fees | *Placeholder `INR 50L–2Cr+/yr` reflects multi-vendor enterprise scale* | **Verified NSE/BSE fee floor alone easily exceeds `INR 50L+/yr` before institutional vendor & news contracts.** |

### Specific Costs That Invalidate the Original Estimates
- **Invalidating `INR 4–15L/yr` (Internal Research):** A single affirmative NSE ruling that EOD factor/risk calculations trigger **Non-Display Usage (`INR 23.90L` CM L1 + `INR 4.60L` Index = `INR 28.50L/yr` excl. GST, `INR 33.63L` incl. 18% GST)** immediately invalidates `INR 4–15L/yr`. Adding `EOD Corporate Data` (`INR 5.00L/yr`), `Order & Trade Data` (`INR 12.50L/yr`), or `CMIE Commercial` + `NSE Indices` pushes internal research far higher.
- **Invalidating `INR 15–45L/yr` (Commercial SaaS):** Selecting **5-minute delayed display** instead of EOD-only (`INR 17.00L` BSE web + `INR 10.00L` BSE app = `INR 27.00L/yr`), triggering **NSE Non-Display (`INR 28.50L/yr`)**, plus `NSE Indices` display/benchmarking royalties + a B2B fundamental API (`INR 6L+`) + `18% GST` drives annual costs cleanly **above `INR 45L–65L+/yr`**.

---

## 5. Vendor Evidence Quality Audit (`CMOTS`, `Accord Fintech`, `Capitaline`, `FinEdge`)

*(Note: Vendor marketing pages returned via `search_web` generally did not carry explicit page publication dates; verification date across all sources below is **2026-12-02**.)*

| Vendor | What Public Documentation Actually Confirms (with URL) | Claims NOT Proven Publicly (Require Written Vendor Confirmation) |
| :--- | :--- | :--- |
| **CMOTS** (`cmots.com`, `apidatafeed.com`) | • Claims official empanelment with **BSE, NSE, MCX, NCDEX** (`cmots.com`, `apidatafeed.com`, verified 2026-12-02).<br>• Publicly catalogs REST/JSON/XML/CSV endpoints (`GetFinancialResults`, `GetCorporateAnnouncements`, `GetCorporateActions`, `GetSHPItems`, sectoral classification, delayed 5-min BSE / 15-min NSE feeds).<br>• Public Terms/Disclaimer confirm **"as is"** basis, mandatory `"Data Powered by C-MOTS INFOTECH"` attribution, **ban on reselling/redistributing to third-party data vendors**, and notice that **additional exchange-levied statutory charges are billed separately**. | • **NOT proven:** Whether standard commercial API terms allow StockPile to persist raw feeds in PostgreSQL for ML/quant factor computation without separate NSE Non-Display/Derived-Data fees; true **survivorship-free** delisted EOD/fundamental completeness; exact **SEBI `published_at` (`HH:MM IST`)** & immutable `filing_revision` preservation; historical `IndexConstituent` intervals & `TRI` delivery. |
| **Accord Fintech** (`accordfintech.com`, `aceequitynxt.com`) | • Confirms `ACE Equity` / `ACE Equity Nxt` (~40,000 companies: ~7,000 listed, ~33,000 unlisted), 1,750+ financial fields, **14 industry-specific Ind-AS formats**, and *Verification Source (VOS)* links (`accordfintech.com`, `aceequitynxt.com`, verified 2026-12-02).<br>• Mentions `ACE Datafeed (FTP/API)` separately from desktop/web `ACE Equity Nxt`.<br>• **Critical Term:** `aceequitynxt.com` Terms restrict `ACE Equity Nxt` strictly to **internal use only**, **prohibit integration/consumption in other external applications (even within subsidiaries)**, and require 7-day deletion upon termination (`accordfintech.com` adds "as is" / Mumbai arbitration). | • **NOT proven:** Whether **`ACE Datafeed`** contracts permit external SaaS display/redistribution or derived scoring; NSE/BSE exchange pass-through coverage; **survivorship-free** delisted EOD price continuity; exact `published_at` timestamps (`HH:MM IST`) vs fiscal period dates; historical index constituents/`TRI`; pricing. |
| **Capitaline** (`capitaline.com`) | • Confirms 1,500+ datapoints on listed and unlisted Indian firms (`10–15+ years`), cloud/browser (`Capitaline AWS`, `Capitaline Alpha`) delivery (`capitaline.com`, verified 2026-12-02).<br>• **Critical Term:** `capitaline.com` Terms explicitly restrict use to **internal use only**, **ban wide-area/cloud exposure outside authorized premises**, and **prohibit providing commercial advisory, research, or data-processing services to third parties**. | • **NOT proven:** Existence, pricing, or legal availability of a commercial SaaS API tier overriding the internal-only restriction; **survivorship-free** delisted EOD prices; exact `published_at` timestamps & immutable revision history; exchange pass-through compliance; index `TRI`/constituents. |
| **FinEdge API** (`finedgeapi.com`) | • Public pricing page confirms `Basic (Free Forever, sample tickers)`, `Individual (INR 2,000/mo billed quarterly)`, `Professional (INR 5,000/mo billed annually)`, `Enterprise (starts INR 50,000/mo)`, and `300 calls/min` rate limit (`finedgeapi.com`, verified 2026-12-02).<br>• Public docs confirm JSON REST endpoints for P&L/BS/CF, 500+ ratios, shareholding patterns, corporate actions, prices, and announcements (`finedgeapi.com`, verified 2026-12-02). | • **NOT proven:** **Official NSE/BSE exchange authorization/empanelment** (not verified in `finedgeapi.com` search summaries); whether `Enterprise` covers NSE/BSE external display, Non-Display, or Derived-Data fees; **survivorship-free** delisted NSE/BSE ticker coverage; exact `published_at` timestamps & standalone vs consolidated track isolation; historical depth. |

---

## 6. Final Recommendation: Shortlist, 2B Entry Gates & Infeasibility Triggers

### 6.1 Retained Shortlist (No Vendor Selected)
1. **Direct Exchange & Index Track (Required Anchor for `is_official_feed=True` & Legal Compliance):**  
   - **NSE Data & Analytics + NSE Indices Limited** (`nseindia.com`, `niftyindices.com`)  
   - **BSE Data (`Self Data Feed`) + BSE Index Services** (`marketdata.bseindia.com`, `bseindices.com`)
2. **Indian B2B Fundamental, Corporate-Action & Disclosure Shortlist:**  
   - **CMOTS Internet Technologies** *(leading external-fintech API candidate pending PIT/delisted/pass-through proof)*  
   - **Accord Fintech (`ACE Datafeed` only — NOT `ACE Equity Nxt`)** *(leading Ind-AS multi-template candidate pending external API rights & PIT proof)*  
   - **Capitaline** *(contingent on whether an external commercial API license exists overriding standard internal-only terms)*  
   - **FinEdge API** *(contingent on proving NSE/BSE exchange compliance, delisted history, and PIT/consolidation rigor)*
3. **Internal-Only Research Baseline Candidate (Excluded from External SaaS):**  
   - **CMIE `Prowessdx` / `ProwessIQ`** *(viable strictly for internal `L2–L3` research if commercial pricing fits and redistribution is not needed)*.

### 6.2 Minimum Written Evidence Required Before Authorizing Recommendation 2B
StockPile should **not** authorize Recommendation 2B until all **five** written artifacts are obtained:
1. **Written NSE & BSE Classification Rulings:** Formal confirmation from `NSE Data & Analytics` (and `BSE Data Sales`) specifying whether EOD research, `RiskEngine` calculations, derived factor scores, and `PAPER` portfolio valuation trigger **Non-Display** or **Derived-Data** fees.
2. **Current Dated Written Price Quotes:** Formal quotes for the chosen deployment mode (`Internal Research` vs `EOD Commercial Display`) from shortlisted exchanges/indices (`NSE`, `BSE`, `NSE Indices`, `BSE Index Services`) and B2B vendor(s).
3. **Contractual Rights Confirmation:** Executed-draft terms confirming PostgreSQL storage, derived-score display, and explicit allocation of NSE/BSE statutory pass-through fees.
4. **Offline Sample Data Audit (`>= 5` Active + `>= 3` Delisted + Financial/Non-Financial Companies):** Raw vendor JSON/CSV samples passing StockPile's ingestion checks (`ISIN`, `delisted_date`, unadjusted OHLCV, exact `CorporateAction` ratios, normalized `INR`, separate `is_consolidated`, `filing_revision`, and timezone-aware `published_at`).
5. **Owner Budget & Compliance Sign-Off:** Confirmed total annual cost (including `18%` GST and index fees) aligned with business model.

### 6.3 Conditions Making the Current MVP Package Commercially or Technically Infeasible
- **Commercial Infeasibility:** Triggering NSE's `INR 23.90L/yr` Non-Display + `INR 4.60L/yr` Index Feed (`INR 28.50L/yr` excl. GST) on EOD factor research for an unmonetized startup, or attempting live/5-minute delayed multi-user display (`INR 27.00L/yr` BSE alone) without revenue scale.
- **Technical Infeasibility:** If shortlisted B2B APIs overwrite historical quarters without immutable `filing_revision` / `published_at` timestamps or omit delisted NSE/BSE histories, leaving StockPile unable to achieve genuine survivorship-free `L2–L4` validation without either CMIE (internal-only) or building a dedicated SEBI XBRL/corporate-action normalization pipeline directly atop `BSE Self Data Feed` + `NSE EOD Corporate Data`.
