# StockPile — Phase 1 Recommendation 2A Closure & Deployment Strategy Decision Memo

**Date:** 2026-12-02 (IST) | **Status:** Planning & Decision Baseline Only *(Recommendation 2A and its Correction Addendum accepted as completed research)*  
**Strict Posture:** Zero implementation, vendor contact, procurement, integration, repository edits, commits, database writes, or Stage 1.4 WS4 authorization. All unresolved facts and owner decisions are explicitly flagged.

---

## Executive Recommendation

**Recommend Strategy C — Hybrid (`Internal Research Validation Followed by a Separately Licensed Commercial Data Layer`).**

**Why Strategy C wins on current verified evidence:**
1. **Zero Premature Commercial Burn Before Empirical Proof:** Both canonical databases (`stockpile_db`, `stockpile_test_db`) hold **`0` domain rows**, and all Stage 1.3–1.4 outputs are strictly **`L1_TECHNICAL`** synthetic validations (`SYNTH_NIFTY_36`). Spending tens of lakhs annually on external display/index licensing (`Strategy B`) before proving whether StockPile's `21` factors, `CompositeScorer` weights, and regimes hold empirical `L2–L3` edge on real Indian equities risks funding an unvalidated product.
2. **Solves India's Internal-vs.-SaaS Vendor Legal Mismatch:** Several top Indian research datasets (`CMIE Prowessdx/ProwessIQ`, `Capitaline`, `Accord ACE Equity Nxt`) prohibit external commercial SaaS redistribution under standard terms, whereas commercial external-display feeds trigger separate `NSE`/`BSE`/Index pass-through fees and unresolved **Non-Display / Derived-Data** exposures. Strategy C isolates Phase-1 internal validation from Phase-2 commercial licensing behind StockPile's existing `IngestionBatch` (`provenance_tier`) and provider-agnostic Stage 1.1–1.2 schemas.
3. **Avoids Dead-End Lab Trap of Pure Strategy A:** While validating `L2–L3` internally, StockPile can concurrently specify/prepare its missing UI exposure (`/backtesting`, `/watchlists`, `/data` provenance) and P0 hardening without acquiring premature external display licenses—positioning a crisp, evidence-gated commercial launch (`Gate 2` / `Gate 3`).

---

## 1. Strategy-by-Strategy Evaluation Across All 8 Criteria

### Strategy A — Internal Licensed Research First
*Concept: License survivorship-free internal-only NSE/BSE data to validate Stages 1.3–1.6 (`L2–L3`) and proprietary research workflows for the owner/internal team only; no external users.*

1. **Minimum Data Coverage Needed:** Unadjusted daily NSE+BSE EOD OHLCV (`ISIN`, `listed_date`, `delisted_date`, `turnover_inr`, `deliverable_pct`, circuits, suspensions); explicit corporate actions (`SPLIT`, `BONUS`, `DIVIDEND`, `RIGHTS`, `MERGER`, `SYMBOL_CHANGE`); Ind-AS quarterly/annual consolidated & standalone fundamentals with timezone-aware `published_at` and restatement history; dated `MarketCapHistory`; index `PRI`/`TRI` and `[effective_from, effective_to)` historical constituents. *(Intraday ticks, streaming feeds, and news wires excluded initially.)*
2. **NSE/BSE Licensing Questions (`[UNRESOLVED]`):**
   - Does automated EOD factor calculation (`Stage 1.4`), `RiskEngine` risk analytics, `CompositeScorer` derived scoring, and `PAPER` portfolio valuation over Paid EOD/Historical Data trigger NSE's **Non-Display Usage** fixed tariff (`INR 23,90,000/yr` CM L1 + `INR 4,60,000/yr` Index w.e.f. 2026-04-01), given NSE's policy defines Market Data to include EOD data?
   - Does internal quantitative research trigger NSE **Derived Data** licensing even with zero external display?
   - What internal **Index Data Subscription** fees apply for historical `NIFTY` / `SENSEX` `PRI`/`TRI` and constituent intervals?
3. **Cost Drivers (Separated):**
   - *Verified Published Baselines (Excl. 18% GST):* NSE EOD CM (`INR 1,00,000/yr` w.e.f. 2026-04-01) + Historical Trade (`INR 1,10,000/yr` historic PDF — reconfirm 2026); `EODHD Commercial Internal` (`$3,990/yr`, though weak on India PIT/consolidation); potential NSE Non-Display spike (`INR 23.90L` CM L1 + `4.60L` Index = **`INR 28.50L/yr`**) + NSE EOD Corporate Data (`INR 5,00,000/yr` historic PDF).
   - *Unquoted / Quote-Required:* `CMIE Prowessdx/ProwessIQ` Commercial tier; `BSE Self Data Feed` historical + XBRL API; `NSE Indices` & `BSE Index Services` internal subscriptions; `CMOTS`/`Accord`/`Capitaline` internal research quotes.
4. **Realistic Vendor Fit (Based on Verified Evidence Only):**
   - **CMIE (`Prowessdx` / `ProwessIQ`):** Strongest historical survivorship-free fit (`1989–1990+`, vintage extracts), *contingent* on Commercial-tier pricing and confirming `published_at` (`HH:MM IST`) granularity.
   - **Accord (`ACE Equity Nxt` / `ACE Datafeed`) & Capitaline:** Standard terms permit **internal use only**—viable for Strategy A *if* programmatic bulk/API exports, delisted EOD continuity, and `published_at` timestamps are confirmed in writing.
   - **CMOTS / FinEdge:** Technically possible for internal consumption if delisted/`published_at` depth is verified (FinEdge's exchange empanelment remains unverified publicly).
   - **Direct NSE + BSE:** Viable for `is_official_feed=True` raw OHLCV/CA/XBRL, but forces building an in-house multi-sector SEBI XBRL parser and exposes StockPile directly to NSE's Non-Display ruling.
5. **Technical Implications for Stage 1.1–1.4 Architecture:** Zero redesign required. Existing `LocalCSVDataProvider`, `csv_loader.py`, `fundamental_loader.py`, `BacktestEngine`, and `research/` modules ingest vendor dumps cleanly once mapped. Populating `total_equity`, `ebit`, `ebitda`, `total_debt`, `cash_and_equivalents`, `monetary_unit` (`fundamentals`), and `return_type` (`market_indices`) awaits separate schema authorization; until then, `research/fundamentals.py` already handles `total_assets - total_liabilities` fallback.
6. **Capabilities Exposable Without Additional Data Rights:** Full internal owner operation over synthetic `L1` fixtures (`SYNTH_NIFTY_36`) and strictly private/local datasets (`LocalCSVDataProvider`), including Stage 1.3 backtesting, Stage 1.4 factor/regime/DSR diagnostics, `RiskEngine` gates, and `INR 5,000` `PAPER` workflow testing.
7. **Monetization, Targets & Minimum Utility:** **Zero direct external SaaS revenue** under Strategy A (internal research / proprietary signal discovery only). Future monetization requires either launching a SEBI-regulated entity (RA/IA/PMS/AIF) or transitioning to commercial software licensing (`Strategy C`).
8. **Major Risks:** *Commercial:* Indefinite R&D cost without user validation; vendor lock-in to internal-only vendors (`CMIE`/`Capitaline`) that cannot carry forward to external SaaS. *Technical:* Missing `published_at` timestamps or delisted gaps in chosen vendor. *Regulatory:* Unexpected NSE Non-Display assessment (`INR 28.50L/yr+`) rendering solo internal EOD research uneconomical.

---

### Strategy B — Commercial Multi-User Product First
*Concept: Acquire external-display market/fundamental licenses, finish missing UI pages and P0 security hardening, and launch a commercial multi-user Indian equity intelligence platform immediately.*

1. **Minimum Data Coverage Needed:** Broad active (+ ideally delisted) NSE/BSE EOD or 15-min delayed OHLCV, corporate actions, normalized Ind-AS quarterly/annual financials (`Consol`/`Stand`), shareholding, corporate announcements, and `NIFTY`/`SENSEX` `PRI`/`TRI` benchmarks. Real-data multi-stock backtesting still requires survivorship-free delisted + `published_at` discipline unless disabled in UI until verified.
2. **NSE/BSE Licensing Questions (`[UNRESOLVED]`):**
   - Exact fees across **Website vs. Mobile App** mediums (`NSE` and `BSE` bill mediums separately) for **EOD-only vs. 15-min vs. 5-min delayed display**.
   - **Critical Derived-Data Question:** Do StockPile's external-facing `CompositeScorer` (`0–100`), factor ranks, and `RiskEngine` metrics computed over NSE prices require NSE **Derived Data** + **Non-Display Usage** licenses?
   - Do third-party B2B APIs (`CMOTS`, `FinEdge`, `Accord ACE Datafeed`) include external NSE/BSE display & index rights, or are exchange/index agreements billed directly to StockPile?
3. **Cost Drivers (Separated):**
   - *Verified Published Baselines (Excl. 18% GST):* NSE Website EOD (`INR 1,00,000–1,10,000/yr` per medium) or 15-min Delayed (`INR 90,000/yr` per medium); BSE Website 15-min (`INR 5,00,000/yr`) or 5-min Web (`INR 17,00,000/yr`) + Mobile (`INR 10,00,000/yr`); `FinEdge Enterprise` (`starts INR 6,00,000/yr`); `EODHD Enterprise` (`$24,990/yr`); plus potential NSE Non-Display (`INR 23.90L` CM L1 + `4.60L` Index = `INR 28.50L/yr`) and NSE Corporate Data (`INR 5,00,000/yr`).
   - *Unquoted / Quote-Required:* `CMOTS` / `Accord ACE Datafeed` external fintech display tiers; `NSE Indices` & `BSE Index Services` commercial display & benchmarking royalties; `BSE Corporate Data API`.
4. **Realistic Vendor Fit (Based on Verified Evidence Only):**
   - **CMIE (`Prowess` / `Prowessdx`):** **Disqualified** (strict ban on external commercial redistribution).
   - **Capitaline & Accord `ACE Equity Nxt`:** **Disqualified under public Terms** (ban external apps/third-party advisory services; `ACE Datafeed` external SaaS permissibility remains unverified).
   - **CMOTS:** Strongest documented B2B fintech fit (permits display on approved customer websites with `"Data Powered by C-MOTS INFOTECH"` attribution), **but** explicitly notes statutory exchange fees are billed separately and lacks public proof of PIT `published_at` + delisted EOD + `TRI` depth.
   - **FinEdge (`Enterprise`):** Public pricing (`INR 50k+/mo`) exists, **but** exchange empanelment, external redistribution pass-throughs, delisted depth, and PIT `published_at` are unconfirmed.
   - **Direct NSE + BSE:** Compliant `official_feed`, **but** lacks normalized multi-year ratios/fundamentals out-of-the-box without heavy internal XBRL engineering.
5. **Technical Implications for Stage 1.1–1.4 Architecture:** Heavy upfront engineering required *before* launch: production `secret_key`/`debug`/CORS validation, `/auth/*` rate limits, JWT `jti` revocation, decoupling backtest `AsyncSession` / HTTP lifecycle (`ValueError -> 422`), `PortfolioSnapshot` writer, N+1/scanner query optimization, `docker-compose.yml` frontend fix, and building `/backtesting`, `/watchlists`, `/data` UIs—**while** running on unvalidated `L1` empirical factor weights.
6. **Capabilities Exposable Without Additional Data Rights:** Without licensed commercial feeds, Strategy B can expose **only** synthetic (`L1_TECHNICAL`) backtest/risk demos, Indian delivery cost modeling (`IndianTradingCosts`), and bring-your-own-CSV portfolio/backtest tools. It **cannot** expose real NSE/BSE prices, `NIFTY`/`SENSEX` benchmarks, or real Indian company financials to users.
7. **Monetization, Targets & Minimum Utility:**
   - *Targets:* Indian DIY retail/HNI equity investors, independent research analysts, or boutique wealth/PMS teams (B2B SaaS).
   - *Minimum Paid Utility:* Reliable multi-year financials (`Consol`/`Stand`), corporate announcements, clean watchlists/screening, corporate-action-adjusted charts, and real-data backtesting across NSE/BSE—**impossible with `0` DB rows**.
8. **Major Risks:** *Commercial:* Highest fixed-cost cash burn (`~INR 15–50L+/yr+` if 5-min delayed + Non-Display + B2B API trigger) before proving signal accuracy or user retention. *Regulatory (SEVERE):* Monetizing `STRONG_BUY`/`BUY`/`SELL` `Decision` badges or `TradeProposal` targets to external users risks violating **SEBI Research Analyst (RA) / Investment Adviser (IA)** regulations without registration. *Technical/Security:* Deploying unhardened auth/backtest infrastructure and unvalidated `L1` quant weights straight to public users.

---

### Strategy C — Hybrid (`Internal Research Validation Followed by Separately Licensed Commercial Data Layer`)
*Concept: Phase 1 validates `L2–L3` on internal licensed data while exposing synthetic/BYOD tooling and building missing UI/P0 specs; Phase 2 contracts a separately licensed external-display data layer only after empirical utility, legal posture, and unit economics pass formal gates.*

1. **Minimum Data Coverage Needed:**
   - *Phase 1 (Internal Validation):* Same survivorship-free EOD + CA + PIT Ind-AS fundamentals + index `PRI`/`TRI` & `[effective_from, effective_to)` constituents as Strategy A (`0` intraday, `0` external display).
   - *Phase 2 (Commercial Layer):* Clean EOD-only (or 15-min delayed) commercial display + normalized fundamentals + corporate announcements legally cleared for external SaaS users.
2. **NSE/BSE Licensing Questions (`[UNRESOLVED]`):**
   - Phase 1 resolves **only** internal EOD research, `Non-Display`, and internal `NSE Indices` / `BSE Index` questions *without* paying open website/mobile display fees upfront.
   - Phase 2 resolves external **EOD-only display** (`INR 1.00–1.10L/medium` NSE vs `INR 5.00L` BSE 15-min), **Derived Data** (`CompositeScorer`), and external benchmark display royalties *only after* Phase 1 confirms genuine product value.
3. **Cost Drivers (Separated):**
   - *Phase 1 Published / Quote-Only:* Defers `BSE 5-min Web+App (INR 27L/yr)` and commercial external display fees completely; bounds initial spend to Phase-1 internal research feeds (pending NSE Non-Display ruling + CMIE/B2B internal quote).
   - *Phase 2 Published / Quote-Only:* Adds commercial display/B2B API + Index display + `18% GST` *only when backed by validated `L2–L3` research and commercial Go-to-Market approval*.
4. **Realistic Vendor Fit (Based on Verified Evidence Only):** Uses the strongest tool for each job without license contamination:
   - *Phase 1:* Evaluates `CMIE Prowessdx` (commercial internal), `Accord` internal, `Capitaline` internal, or `NSE/BSE` internal EOD/XBRL to test true survivorship-free `L2–L3` factor validity.
   - *Phase 2:* Separately contracts an external-display-compliant layer (`CMOTS` commercial API + exchange clearances, `Accord ACE Datafeed` *if* SaaS rights confirmed, or `BSE Self Data Feed` + `NSE EOD Display`), never reusing internal-only databases for external display.
5. **Technical Implications for Stage 1.1–1.4 Architecture:** **Optimal architectural alignment.** Stage 1.1–1.2 PostgreSQL schemas, `IngestionBatch` (`provenance_tier`, `source`), and [base.py](../backend/app/data/providers/base.py) provider ABCs already separate ingestion from engines (`BacktestEngine`, `research/`, `AnalysisService`). Phase 1 and Phase 2 remain cleanly isolated across separate DB environments/provenance sources—zero wasted engine work.
6. **Capabilities Exposable Without Additional Data Rights (During Phase 1):** While internal `L2–L3` validation runs in parallel, StockPile can expose: (a) local/private internal UI for `/backtests/*`, `/watchlists/*`, `/data/*`, and `/stock-analysis`; and (b) optional public/closed-beta **educational/sandbox demos** strictly watermarked `L1_TECHNICAL` (`is_synthetic=True`) showcasing Indian statutory cost math (`T+1`, FIFO, STT/stamp/GST), `RiskEngine` VaR/CVaR/drawdown checks, and bring-your-own-CSV backtesting.
7. **Monetization, Targets & Minimum Utility:**
   - *Phase 1:* Zero commercial pricing (focus on proving real-data value and product utility).
   - *Phase 2:* Targets **self-directed Indian quant/fundamental researchers and institutional/RIA research desks** via **research-workbench SaaS** (charging for deterministic backtesting, PIT screening, risk diagnostics, and announcement workflows—explicitly reframing or gating `BUY`/`SELL` `Decision` outputs per SEBI legal review).
8. **Major Risks:** *Integration Delta:* Mapping two different vendor schemas if Phase 1 uses `CMIE` and Phase 2 uses `CMOTS`/`BSE` (mitigated by `csv_loader.py` canonical intermediate format). *Shared NSE Risk:* If NSE rules internal EOD quant research triggers `INR 28.50L/yr` Non-Display immediately, even Phase-1 internal validation becomes expensive for a pre-revenue startup—making **getting NSE's written ruling at Gate 1** the single most decisive risk-reduction action.

---

## 2. Decision Comparison Matrix

| Dimension | Strategy A (Internal Research First) | Strategy B (Commercial SaaS First) | Strategy C (Hybrid — Recommended) |
| :--- | :--- | :--- | :--- |
| **Capital Risk Before Proof of Alpha** | Low–Moderate *(subject to NSE Non-Display ruling)* | **Extreme** *(commits to display + vendor + index fees on `L1` unvalidated factors)* | **Lowest controllable exposure** *(gates commercial fees behind `L2–L3` proof)* |
| **Vendor Legal Compatibility** | Compatible with `CMIE`, `Capitaline`, `ACE Equity Nxt` | **Eliminates `CMIE`, `Capitaline`, `ACE Equity Nxt`** | Uses best internal research vendor in P1, compliant display vendor in P2 |
| **Time to External User Feedback** | Slow / None | Fast *(if licenses cleared)*, **high failure/regulatory risk** | Balanced: sandbox/UI & P0 hardening built in P1; real SaaS launched after `Gate 2` |
| **SEBI RA / IA Exposure** | Minimal *(internal research only)* | **Immediate / High** if `Decision` labels are sold externally | Managed deliberately at `Gate 2` before commercial launch |
| **Reuse of Stage 1.1–1.4 Codebase** | Full (`L2–L3` engine validation) | Full engines, **high P0/UI rework pressure** | **Full + phased** (zero throwaway architecture) |

---

## 3. Staged 90-Day Planning Roadmap (Planning Gates Only — Not Implementation Authorization)

> **Authorization Notice:** Every milestone below is a **planning/governance schedule**. No vendor outreach, code changes, migrations, or Stage 1.4 WS4 work may begin without explicit owner authorization at each gate.

### Days 1–30 — Licensing Clarity, Governance Hygiene & Design Specs
- **Track 1 — Authorized Vendor & Exchange Clarification Scope (Pending Owner Sign-Off to Contact):**
  - Prepare exact written inquiry packets for: **(1) NSE Data & Analytics** (Non-Display applicability to Paid EOD/Historical backtesting + Derived-Data classification for `CompositeScorer`/factor ranks + current 2026-04-01 PDFs), **(2) NSE Indices & BSE Index Services** (internal vs EOD display `TRI` + constituent interval pricing), **(3) BSE Self Data Feed** (Corporate Data/XBRL + Historical quotes), **(4) CMIE** (Commercial vs non-educational tier eligibility & `published_at`), and **(5) CMOTS / Accord `ACE Datafeed` / FinEdge** (external display rights, exchange pass-throughs, delisted tickers, `published_at`, sample extracts).
- **Track 2 — Zero-Data-Cost Architecture & UI Specs:**
  - Draft bounded specs for: (a) UI exposure of existing `/api/v1/backtests/*`, `/watchlists/*`, `/data/*` and `/stock-analysis` call deduplication; (b) P0 pre-deployment hardening (`config.py` prod validator, `/auth/*` rate limiting + `jti` revocation, decoupled backtest DB sessions/`422` mapping, `docker-compose.yml` frontend fix).
- **Gate 1 (Day 30 Decision Point):** Owner reviews written NSE Non-Display ruling + vendor sample schemas/quotes -> decides whether Phase-1 internal dataset budget is viable (**Go/No-Go to authorize `2B` Phase-1 ingestion**).

### Days 31–60 — Phase-1 Empirical Validation & Platform Catch-Up *(Contingent on Gate 1 Authorization)*
- **Track 1 — Phase-1 Internal `2B` Ingestion & `L2–L3` Empirical Audit:**
  - Build normalized ingestion adapter for the selected Phase-1 internal feed; populate an isolated research DB (`stockpile_db` post-backup); verify `ISIN`, delisted continuity, CAs, `published_at < 15:30 IST`, and consolidated/standalone separation.
  - Execute empirical `L2–L3` audit over `Stage 1.3 BacktestEngine` & `Stage 1.4` (`21` factors, PSD HAC, JT tranches, regime OLS) on real Indian equities to determine which signals survive costs/slippage/survivorship.
- **Track 2 — UI & P0 Hardening Implementation:**
  - Expose backtesting, watchlist, and data-provenance UI over synthetic/internal workspaces and apply P0 security/runtime hardening.
- **Gate 2 (Day 60 Decision Point):** Evaluate real-data `L2–L3` results + **SEBI RA/IA vs. quantitative software legal review** (specifically addressing `BUY`/`SELL` `Decision` labels & `TradeProposal` framing) + decide whether Stage 1.4 WS4 or Stages 1.5–1.6 merit authorization.

### Days 61–90 — Commercial Layer Sizing, Unit Economics & Beta Readiness *(Contingent on Gate 2 Authorization)*
- **Track 1 — Commercial Data Layer & Pricing Model:**
  - Lock exact Phase-2 commercial display licensing stack (`EOD-only` display preferred initially over `5-min` delayed to control BSE/NSE costs), verify vendor redistribution pass-throughs, and validate subscription pricing vs fixed exchange/vendor annual floors + `18% GST`.
- **Track 2 — Provenance Firewall & Controlled Beta Readiness:**
  - Verify strict DB separation ensuring internal-only vendor rows (`CMIE`, internal research dumps) cannot leak into any commercial instance; complete multi-user load/timeout testing on decoupled backtests and external UI disclaimers.
- **Gate 3 (Day 90 Go-to-Market Decision):** Owner approves/defers Phase-2 commercial contracts and closed-beta launch.

---

## 4. Explicit Open Questions & Owner Decisions Required Next

1. **Vendor Engagement Authorization:** Does the owner authorize sending the bounded written inquiry packets (`Gate 1` prep) to NSE Data & Analytics, BSE, NSE Indices, CMIE, CMOTS, Accord, and FinEdge?
2. **Initial Deployment Posture:** Confirm adoption of **Strategy C (Hybrid)** and set an indicative annual Phase-1 data budget ceiling (accounting for the unresolved `INR 28.50L/yr+` NSE Non-Display exposure).
3. **Regulatory Product Positioning:** Decide whether external StockPile will launch purely as **quantitative research/backtesting software** (removing/reframing retail `BUY`/`SELL` `Decision` calls) or pursue **SEBI Research Analyst / Investment Adviser** compliance.
4. **Parallel Engineering Scope:** Decide separately whether to authorize Stage 1.3 frontend exposure / P0 hardening specs while data due diligence proceeds.
