# StockPile — Phase 0 Stage 0.4 Report: Canonical `AnalysisResult` & API Integration

**Date:** 2026-11-28  
**Status:** Complete (Independent QA Approved; Awaiting Stage 0.5 Authorization)  
**Operating Mode:** `PAPER` only (`INR 5,000` initial capital; live trading & Stage 0.3 analytical engines untouched)  
**Database Migration State:** `52711de87331 (head)` (no schema changes required in Stage 0.4)

---

## 1. Executive Summary

Stage 0.4 implemented the canonical `AnalysisResult` Pydantic v2 contract (`ADR-008`) and integrated StockPile's corrected Stage 0.3 engines end-to-end through FastAPI (`/api/v1/analysis/*`), an orchestration/persistence service (`AnalysisService`), and atomic PostgreSQL persistence (`stock_analyses`). All seven findings surfaced by independent QA/security review (`2` High, `4` Medium, `1` Low) were resolved and verified clean by independent read-only re-audit (`APPROVED`).

Post-final-edit verification results:
- **Core Test Suite (`.venv`, Python `3.11.9`):** `.\.venv\Scripts\python.exe -m pytest tests/ -v` -> **`136 passed in 3.82s`** (`0` failed, `0` skipped; `130` Stage 0.1–0.3 tests + `6` Stage 0.4 contract/API/DB tests)
- **Independent QA Re-Verification (`qa-security-engineer`, read-only):** **`APPROVED`** (`pytest tests/ -v`: `136 passed in 3.67s`, `0` remaining findings)
- **Lint (`ruff check`) across all 6 Stage 0.4 files:** **`All checks passed!`** (exit `0`)
- **Type Check (`mypy --explicit-package-bases --ignore-missing-imports --follow-imports=silent`) across 5 Stage 0.4 source files:** **`Success: no issues found in 5 source files`** (note: `--follow-imports=silent` isolates Stage 0.4 from pre-existing type errors in untouched `backend/app/core/security.py` and `backend/app/api/portfolio.py`)
- **Bytecode (`compileall -q backend ml tests`):** exit `0`
- **PostgreSQL & Alembic (`stockpile_db` & `stockpile_test_db`):** `52711de87331 (head)`, `alembic check` -> `No new upgrade operations detected.`, and `0` rows across `users`, `instruments`, `stock_analyses`, `market_prices`, `fundamentals`, and `news_events` (zero test leakage).

---

## 2. Canonical `AnalysisResult` & Adapter Architecture

### 2.1 `AnalysisResult` Contract ([contracts.py](file:///d:/Projects/StockPile/backend/app/engines/contracts.py))
Implemented on Pydantic v2 with strict financial integrity enforcement:
- **Core `ADR-008` Fields:** `symbol` (`min_length=1, max_length=32`), `component` (`min_length=1, max_length=32`), `score: float | None`, `signals: list[dict[str, Any]]`, `evidence: list[dict[str, Any]]`, `warnings: list[str]`, `data_timestamp: str | None`, `data_coverage: float`, `methodology_version: str`.
- **Stage 0.4 Integrity Extensions:** `confidence: float | None`, `insufficient_evidence: bool`, `missing_fields: list[str]`, `decision: str | None`, `provenance: dict[str, Any]`, `metrics: dict[str, Any]`, and helper `unavailable_analysis_result(...)`.
- **Validators & Invariants:**
  - Finite numeric validation rejecting `bool`, `NaN`, and `Inf` across `score` (`[0, 100]`), `data_coverage` (`[0, 1]`), `confidence` (`[0, 1]`), and recursively across `signals`, `evidence`, `provenance`, and `metrics` (`_assert_no_non_finite`).
  - Bidirectional `_enforce_insufficient_evidence_invariant`: rejects `insufficient_evidence=True` with non-`None` `score` AND rejects `insufficient_evidence=False` with `score=None`.
  - `_validate_data_timestamp` enforcing valid ISO-8601 date (`YYYY-MM-DD`) or datetime strings (while `AnalysisService` emits timezone-aware UTC ISO-8601 `+00:00` timestamps via `_date_to_utc_iso`).

### 2.2 Six Deterministic Engine Adapters
Preserved all Stage 0.3 engine dataclasses/methods untouched (`fundamental`, `technical`, `sentiment`, `quant`, `risk`, `scoring`):
- **`adapt_technical_result`:** Maps `TechnicalResult` (`score`, `score_breakdown`, `indicators`, `signals`, `evidence`, `data_quality`, `data_coverage`, `insufficient_evidence`, `missing_fields`).
- **`adapt_fundamental_result`:** Maps `FundamentalResult`, extracting `score_breakdown`, `piotroski_detail` (`raw_score`, `evaluable_criteria`, `normalized_score_0_100`, `proxies_used`), and `altman_z` without silent imputations.
- **`adapt_sentiment_result`:** Guards `result is None`, `items_count <= 0`, and `num_positive + num_negative + num_neutral <= 0` so zero or whitespace-only news returns `unavailable_analysis_result(...)` (`score=None`, `insufficient_evidence=True`) instead of a fabricated neutral `50.0`.
- **`adapt_quant_result`:** Scales `FactorScores` (`0–1` -> `0–100`) and includes `MarketRegime` context; requires valid cross-sectional rank (`score=None`, `insufficient_evidence=True` when `< 2` instruments or `NaN` composite).
- **`adapt_risk_result`:** Maps pre-trade `RiskCheckResult` (`100.0` passed, `0.0` rejected, `None` when `insufficient_evidence`) and `PortfolioRiskReport` (`insufficient_evidence`, `risk_warnings`, `data_coverage`, portfolio risk metrics), taking `min` coverage across supplied inputs and keeping `score=None, insufficient_evidence=True` whenever pre-trade `check_result` is absent or `portfolio_report.insufficient_evidence` is true.
- **`adapt_composite_result`:** Maps `CompositeDecision`, collecting warnings and vetoes, forcing `score=None`, `insufficient_evidence=True`, and `decision="INSUFFICIENT_EVIDENCE"` if `composite_score` is non-finite.

---

## 3. Orchestration, Persistence & API Endpoints

### 3.1 `AnalysisService` ([analysis_service.py](file:///d:/Projects/StockPile/backend/app/services/analysis_service.py))
- **DB-First Loading & Optional Provider Fallback:** Queries `ExchangeListing`/`Instrument`, `MarketPrice`, `Fundamental`, `NewsEvent` (whitespace headlines stripped), `MarketIndex`, and DB cross-sectional `DailyReturn` + `Fundamental` factor universe. Falls back cleanly via `await asyncio.to_thread(...)` when DB price data is absent, normalizing Yahoo Finance `returnOnEquity` (`* 100.0`) and `debtToEquity` (`/ 100.0`) strictly by Yahoo provenance while preserving explicit `0.0` values (`_yahoo_info_to_fundamental_dict`). Supports `reference_date` filtering across DB and provider series and lean loading (`include_fundamentals=False, include_news=False, include_quant=False`) on `/technical`.
- **Calendar & Engine Safety:** Evaluates data staleness via `IndianMarketCalendar.trading_days_count` in `IST` so weekends/NSE holidays do not trigger false `STALE_DATA` vetoes, while negative day deltas on future-dated bars remain negative (`< 0`), trigger `RiskEngine` Gate 2 rejection and `STALE_DATA`, and emit explicit clock-skew warnings. Isolates engine failures per component so partial crashes record `insufficient_evidence=True` without blocking remaining evidence or fabricating scores; runs `RiskEngine` under `PAPER` mode (`settings.initial_capital == INR 5,000`).
- **Persistence Without Schema Migration:** Reuses existing `StockAnalysis` ORM schema (`52711de87331`) storing canonical and component `AnalysisResult` payloads cleanly inside JSONB `evidence` and `data_quality` columns using atomic PostgreSQL `ON CONFLICT (instrument_id, analysis_date) DO UPDATE`. Backward-compatible fallback in `get_persisted_analysis` handles legacy rows lacking a `"canonical"` JSONB blob (`INSUFFICIENT_EVIDENCE` -> `score=None`). Unregistered symbols run in read-only research mode returning `persisted=False` without fabricating surrogate `Instrument`/ISIN rows.

### 3.2 FastAPI Router & Schemas ([analysis.py](file:///d:/Projects/StockPile/backend/app/api/analysis.py), [schemas.py](file:///d:/Projects/StockPile/backend/app/api/schemas.py))
All four endpoints enforce JWT authentication (`Depends(get_current_user)`), `_SYMBOL_PATH` validation (`min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._&-]+$"` -> `422`), `exchange` validation (`NSE|BSE`), and client-safe HTTP status mapping (`404` missing data/persisted row, `502` upstream provider failure, `500` internal database failure without raw `SQLAlchemyError` leakage):
- `GET /api/v1/analysis/{symbol}` -> `AnalysisResponse` (`full_analysis`)
- `GET /api/v1/analysis/{symbol}/latest` -> `AnalysisResponse` (`latest_persisted_analysis`)
- `GET /api/v1/analysis/{symbol}/technical` -> `TechnicalAnalysisResponse` (`technical_analysis`)
- `GET /api/v1/analysis/{symbol}/fundamental` -> `FundamentalAnalysisResponse` (`fundamental_analysis`)

---

## 4. QA Findings & Resolution Summary

Independent read-only audit by `qa-security-engineer` initially returned `CHANGES_REQUIRED` with `7` findings (`2` High, `4` Medium, `1` Low), all resolved and verified `APPROVED` upon re-audit:
1. **High — Raw DB/Provider Exception Leakage:** Logged raw `SQLAlchemyError`/provider details internally via `structlog` and mapped all 4 routes to static client-safe `500` (`"Internal database error"`) and `502` (`"Upstream market data provider unavailable"`) details.
2. **High — `AnalysisResult` & Adapter Invariants:** Enforced bidirectional `insufficient_evidence <=> (score is None)`, finite `[0, 1]` `confidence`, ISO-8601 `data_timestamp` + UTC `+00:00` service normalization, `adapt_risk_result` propagation of `PortfolioRiskReport` metadata/insufficiency, `adapt_composite_result` NaN override, and `adapt_sentiment_result` zero-analyzed count guard.
3. **Medium — Unvalidated `{symbol}` Path Param:** Enforced `_SYMBOL_PATH` regex/length constraints across all 4 endpoints (`422` on whitespace/`>32` chars).
4. **Medium — Yahoo `roe` Unit Scaling:** Added provenance-gated `roe * 100.0` alongside `debt_to_equity / 100.0` in `_yahoo_info_to_fundamental_dict`, preserving `0.0`.
5. **Medium — Blocking Sync Provider I/O & Full Scan in `/technical`:** Wrapped sync provider calls in `asyncio.to_thread(...)` and skipped unused DB/provider tables on `/technical`.
6. **Medium — Calendar Staleness, Future-Bar Clamp & `reference_date` Filtering:** Switched to `IndianMarketCalendar.trading_days_count` + `IST`, surfaced negative age + stale veto on future-dated bars, and filtered DB/provider context by `<= reference_date`.
7. **Low — Schema Default, Whitespace News, Legacy Row Fallback & Test Coverage:** Changed `ScoreBreakdown.composite_score` default to `None`, stripped whitespace headlines, safeguarded legacy `INSUFFICIENT_EVIDENCE` deserialization, and expanded [tests/test_analysis_integration.py](file:///d:/Projects/StockPile/tests/test_analysis_integration.py) to `6` comprehensive tests.

---

## 5. Modified & Added Stage 0.4 Files

- **Added:** [backend/app/engines/contracts.py](file:///d:/Projects/StockPile/backend/app/engines/contracts.py), [backend/app/services/__init__.py](file:///d:/Projects/StockPile/backend/app/services/__init__.py), [backend/app/services/analysis_service.py](file:///d:/Projects/StockPile/backend/app/services/analysis_service.py), [tests/test_analysis_integration.py](file:///d:/Projects/StockPile/tests/test_analysis_integration.py), [docs/PHASE0_STAGE_0_4_REPORT.md](file:///d:/Projects/StockPile/docs/PHASE0_STAGE_0_4_REPORT.md)
- **Modified:** [backend/app/api/schemas.py](file:///d:/Projects/StockPile/backend/app/api/schemas.py), [backend/app/api/analysis.py](file:///d:/Projects/StockPile/backend/app/api/analysis.py), [docs/PROJECT_STATE.md](file:///d:/Projects/StockPile/docs/PROJECT_STATE.md), [docs/TODO.md](file:///d:/Projects/StockPile/docs/TODO.md)

---

## 6. Known Limitations & Deferred Stage 0.5+ Scope

- **ML Score Currently `None` at Runtime (`P2`):** `AnalysisService.run_engines` passes `ml_score=None` (Composite weight renormalizes over active engines when `effective_weight >= 0.50` and `scores_available >= 2`) until trained multi-stock model artifacts are produced and integrated (`P2`).
- **Untouched Routers, Paper Execution & Pre-Existing `mypy` Errors (Stage 0.5):** `PaperBroker` DB persistence, proposal approval risk revalidation, DB-backed `scanner`/`risk`/`portfolio` routes (and pre-existing `mypy` errors in untouched `backend/app/api/portfolio.py` and `backend/app/core/security.py`), and Docker startup configuration remain queued for **Stage 0.5**.
- **Frontend Auth & Evidence Rendering (Stage 0.6):** `frontend/app/stock-analysis/page.tsx` and JWT auth integration remain queued for **Stage 0.6** (`evidence` items returned by `/api/v1/analysis/*` are structured dicts per `ADR-008`).
- **Quant Universe Query Scaling:** `_load_db_quant_universe` loads `Fundamental` and `DailyReturn` rows in memory cleanly for small/research universes; SQL window queries can optimize large universes later without changing the service interface.
