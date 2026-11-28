# StockPile — Phase 0 Stage 0.6 Report: Frontend Authentication, Evidence Presentation & API Integration

**Date:** 2026-11-28  
**Status:** Complete (Independent QA Approved; Awaiting Stage 0.7 Authorization)  
**Operating Mode:** `PAPER` only (`INR 5,000` initial capital; no live broker execution; `ml_score = None`)  
**Database Migration State:** `2503e1eb9769 (head)` (no schema migration required in Stage 0.6; verified clean via `alembic check`)

---

## 1. Executive Summary

Stage 0.6 integrated the StockPile Next.js 15 dark-terminal UI end-to-end with the FastAPI/PostgreSQL backend across authentication, market overview, DB instrument search, stock screening, canonical `AnalysisResult` evidence presentation, human-approved paper trading workflows, portfolio accounting views, and portfolio risk/stress testing:
- **Workstream 0.6.1 — Argon2id Migration & Browser Session Security:** Replaced unmaintained `passlib[bcrypt]` with **`argon2-cffi==23.1.0`** (`Argon2id`) removing the 72-byte silent truncation trap across 128-character passphrases while keeping backward-compatible `bcrypt.checkpw` verification (`<= 72` UTF-8 bytes) and transparent automatic rehash-to-Argon2id on login. Paired in-memory access tokens (`ApiClient`) with same-origin `HttpOnly; SameSite=Lax` refresh cookies (`stockpile_refresh_token`, path `/api/v1/auth`) and explicit `/auth/logout` cookie clearing — with **zero `localStorage` or `sessionStorage` credential/token usage**.
- **Workstreams 0.6.2–0.6.6 — Typed Client & DB-Backed Financial Screens:** Built strongly typed API contracts ([types/api.ts](file:///d:/Projects/StockPile/frontend/types/api.ts)), same-origin `ApiClient` ([services/api.ts](file:///d:/Projects/StockPile/frontend/services/api.ts)) with single-flight `401` refresh deduplication, automatic `Idempotency-Key` headers, and structured `422` `RiskEngine` error parsing; added DB-only `GET /api/v1/market/instruments` and `ScannerResult.exchange`; and wired Overview, Market Scanner, Stock Analysis (with TradingView OHLC chart, structured `evidence`, thesis invalidation triggers, Piotroski missing-vs-`0/9` distinction, `ml_score = None` honesty, and inline proposal creation), Portfolio (holdings/orders/trades with 6-decimal statutory fees and nullable mark-to-market preservation), Approvals (`PAPER` receipts & rejections), Risk Centre (`100x` drawdown ratio conversion & 4-key concentration summary + stress testing), and Research Assistant.
- **Workstream 0.6.7 — Lint, Tests, Production Build & Independent QA:** Resolved pre-existing scanner `TS2352` errors, configured non-interactive ESLint, added both backend (`test_stage06_auth_and_market.py`) and frontend (`frontend/tests/frontend.test.ts`) suites, fixed all 7 QA findings (`1 HIGH`, `4 MEDIUM`, `2 LOW`), and obtained `APPROVED` from independent read-only audit.

---

## 2. Authentication Architecture & Browser Flow

1. **Password Hashing (`Argon2id` Migration in [security.py](file:///d:/Projects/StockPile/backend/app/core/security.py) & [auth.py](file:///d:/Projects/StockPile/backend/app/api/auth.py)):**
   - All new registrations via `POST /api/v1/auth/register` hash passwords with `argon2.PasswordHasher()` (`$argon2id$v=19$...`, stored in `User.password_hash` `String(256)`).
   - Legacy `$2a$`/`$2b$`/`$2y$` bcrypt hashes verify via `bcrypt.checkpw` (failing closed if UTF-8 byte length exceeds 72 bytes) and transparently rehash to `Argon2id` on successful `POST /api/v1/auth/login` via `password_needs_rehash(...)` without invalidating existing accounts.
   - Resolved all pre-existing `mypy` typing errors in [security.py](file:///d:/Projects/StockPile/backend/app/core/security.py) and removed the `passlib`/`bcrypt.__about__` compatibility warning.
2. **JWT + `HttpOnly` Cookie Session Lifecycle:**
   - Existing `TokenResponse` JSON contract on `/auth/register`, `/auth/login`, `/auth/refresh` remains intact for API clients/tests.
   - Browser flows operate over same-origin `/api/v1` (proxied by Next.js [next.config.js](file:///d:/Projects/StockPile/frontend/next.config.js) using `BACKEND_INTERNAL_URL`, configured for both host dev and [docker-compose.yml](file:///d:/Projects/StockPile/docker-compose.yml)) with `credentials: 'include'`.
   - Auth responses set `stockpile_refresh_token` (`HttpOnly`, `SameSite=Lax`, `path=/api/v1/auth`, `secure=True` when `Environment.PRODUCTION`); invalid/expired/missing refreshes return `JSONResponse(401)` with explicit cookie deletion `Set-Cookie` headers; `POST /api/v1/auth/logout` clears the cookie.
   - Frontend [AuthContext.tsx](file:///d:/Projects/StockPile/frontend/components/auth/AuthContext.tsx) bootstraps sessions via `/auth/refresh`, keeps `accessToken` solely in JS memory, guards private routes in [AppShell.tsx](file:///d:/Projects/StockPile/frontend/components/layout/AppShell.tsx), and sanitizes redirects via `sanitizeNextPath` (blocking `//`, backslashes, and ASCII control characters).

---

## 3. Frontend Workflows & Financial Integrity

- **Overview ([page.tsx](file:///d:/Projects/StockPile/frontend/app/page.tsx)):** Displays real `/api/v1/market/overview` index summaries (`NIFTY 50`, `SENSEX`, IST `market_status`), provenance (`source`, `retrieved_at`, `is_official_feed`, `warnings[]`), user's primary paper portfolio KPIs, converted drawdown status (`isDrawdownBreached` + `formatDrawdownPct`), and honest unavailable notices when DB data is absent.
- **Market Scanner ([market-scanner/page.tsx](file:///d:/Projects/StockPile/frontend/app/market-scanner/page.tsx)):** Calls authenticated `POST /api/v1/scanner/run` with exchange/sector/cap/trend/volume/score filters and backend-aligned sortable columns, rendering `null` scores as `—` and linking directly to `/stock-analysis?symbol=...&exchange=...`.
- **Stock Analysis & Proposal Workbench ([stock-analysis/page.tsx](file:///d:/Projects/StockPile/frontend/app/stock-analysis/page.tsx)):** Queries DB `GET /api/v1/market/instruments`, `/analysis/{symbol}`, `/market/instruments/{symbol}/history` (`PriceChart`), `/technical`, and `/fundamental`. Surfaces `INSUFFICIENT_EVIDENCE`, missing fields, `ml_score = None` (`Not trained/integrated`), Piotroski `getPiotroskiDisplay` (`—` on `periods === 0` or `< 5` evaluable criteria), Altman Z, quant factor metrics, normalized structured `evidence`, thesis invalidation triggers, and an inline `Create Paper Trade Proposal` form (with `stop_loss` and optional `target_price`).
- **Portfolio, Holdings, Orders & Trades ([portfolio/page.tsx](file:///d:/Projects/StockPile/frontend/app/portfolio/page.tsx)):** Supports creating `PAPER` portfolios (`INR 5,000` default), inspecting holdings (`—` preserved when DB `MarketPrice` is missing), viewing orders and trades with 6-decimal Indian statutory fee breakdowns, and tracking cumulative `realized_pnl`.
- **Approvals ([approvals/page.tsx](file:///d:/Projects/StockPile/frontend/app/approvals/page.tsx)):** Lists `PENDING`/`EXECUTED`/`REJECTED`/`EXPIRED` proposals, supports creating proposals, sends `Idempotency-Key` headers on approval, displays `PAPER` fill/charge/cash settlement receipts, and renders `422` `RiskEngine` `rejections[]` and `400` expiration errors explicitly.
- **Risk & Stress Centre ([risk-centre/page.tsx](file:///d:/Projects/StockPile/frontend/app/risk-centre/page.tsx)):** Displays VaR (95%/99%), CVaR, Sharpe, Sortino, annualized volatility, beta, cash reserve (`0.0%` cash yield disclosure), scaled negative-decimal drawdown gauges (`* 100` against `5%` cap), sector exposure bars (`35%` limit), `concentration` summary (`top_holding_pct`, `top_3_pct`, `herfindahl_index`, `num_holdings`), `risk_warnings[]`, and interactive Nifty shock stress tests (`POST /api/v1/risk/stress-test`).
- **Research Assistant ([assistant/page.tsx](file:///d:/Projects/StockPile/frontend/app/assistant/page.tsx)):** Routed through authenticated `ApiClient.askAssistant()` with explicit non-advisory disclaimer.

---

## 4. Verification Results & Independent QA Findings

### Pre-Existing Defects Fixed & QA Audit Resolution
1. Resolved pre-existing `TS2352` build failure and `GET /api/v1/scanner` contract break in `market-scanner/page.tsx`, crash-prone string `evidence` assumption in `stock-analysis/page.tsx`, missing ESLint configuration, and static placeholder states across `page.tsx`, `portfolio/`, `risk-centre/`, `approvals/`, and `assistant/`.
2. Independent read-only QA (`qa-security-engineer`) Pass 1 flagged `CHANGES_REQUIRED` (`1 HIGH`, `4 MEDIUM`, `2 LOW`), all fixed cleanly and re-verified **`APPROVED`** (`0` remaining findings) on Pass 2:
   - **HIGH #1:** Scaled `RiskEngine` negative decimal drawdown ratios (`-0.1008` -> `-10.08%`, `Math.abs(raw) * 100 > 5`) across `lib/format.ts`, `risk-centre/page.tsx`, and `page.tsx`.
   - **MEDIUM #2:** Updated Risk Centre Position Concentration panel to consume the 4-key `RiskReport.concentration` summary (`top_holding_pct`, `top_3_pct`, `herfindahl_index`, `num_holdings`).
   - **MEDIUM #3:** Added `getPiotroskiDisplay` distinguishing unevaluable/missing fundamentals (`periods === 0` or `< 5` evaluable criteria -> `—`) from genuine `0/9` scores in `stock-analysis/page.tsx`.
   - **MEDIUM #4:** Hardened `sanitizeNextPath` in `lib/format.ts` against backslash (`/\evil.com`) and control-character bypasses via URL origin validation.
   - **MEDIUM #5:** Aligned `NEXT_PUBLIC_API_URL=/api/v1` in [.env.example](file:///d:/Projects/StockPile/.env.example) and set `NEXT_PUBLIC_API_URL=/api/v1` + `BACKEND_INTERNAL_URL=http://backend:8000` in [docker-compose.yml](file:///d:/Projects/StockPile/docker-compose.yml).
   - **LOW #6 & #7:** Returned `JSONResponse(401)` clearing the refresh cookie on `/auth/refresh` failure, synchronized `AppShell.tsx` `?next=` redirect handling, exposed optional `Target INR` input on `stock-analysis/page.tsx`, formatted `6`-decimal statutory charges on `portfolio/page.tsx`, and propagated listing `exchange` in `ScannerResult`.

### Executed Commands & Observed Outcomes (Post-Final Edit)
- **TypeScript:** `npx tsc --noEmit` (in `frontend/`) -> exit **`0`**
- **ESLint:** `npm run lint` (`next lint`, in `frontend/`) -> exit **`0`** (`✔ No ESLint warnings or errors`)
- **Frontend Unit & Security Tests:** `npm test` (`tsc -p tsconfig.test.json && node --test .next-test/tests/frontend.test.js`) -> exit **`0`** (`7` passed, `0` failed across `2` suites, verifying `localStorage`/`sessionStorage` absence, single-flight refresh, `Idempotency-Key`, backslash sanitization, negative drawdown math, and Piotroski missing-vs-`0/9` logic)
- **Production Next.js Build:** `npm run build` (in `frontend/`) -> exit **`0`** (`12/12` static pages generated cleanly)
- **Backend Ruff Lint:** `.venv\Scripts\python.exe -m ruff check backend/app/core/security.py backend/app/api/auth.py backend/app/api/market.py backend/app/api/endpoints.py backend/app/api/schemas.py backend/app/main.py tests/test_stage06_auth_and_market.py` -> exit **`0`** (`All checks passed!`)
- **Backend Mypy Type Check:** `.venv\Scripts\python.exe -m mypy --explicit-package-bases --ignore-missing-imports --follow-imports=silent backend/app/core/security.py backend/app/api/auth.py backend/app/api/market.py backend/app/api/endpoints.py backend/app/api/schemas.py backend/app/main.py` -> exit **`0`** (`Success: no issues found in 6 source files`)
- **Bytecode:** `.venv\Scripts\python.exe -m compileall -q backend ml tests` -> exit **`0`**
- **Pytest Suite:** `.venv\Scripts\python.exe -m pytest tests/ -v` -> exit **`0`** (`145 passed in 6.89s`; QA independent pass: `145 passed in 8.14s`, `0` failed, `0` skipped)
- **Alembic & PostgreSQL:** `alembic current` -> `2503e1eb9769 (head)`; `alembic check` -> `No new upgrade operations detected.`; read-only row count check verified `0` rows across all `24` domain tables in `stockpile_db` and `stockpile_test_db` (`stockpile` and `munchly` untouched).

---

## 5. Modified & Added Stage 0.6 Files

- **Added:** [frontend/types/api.ts](file:///d:/Projects/StockPile/frontend/types/api.ts), [frontend/lib/format.ts](file:///d:/Projects/StockPile/frontend/lib/format.ts), [frontend/components/ui/StateBanner.tsx](file:///d:/Projects/StockPile/frontend/components/ui/StateBanner.tsx), [frontend/components/auth/AuthContext.tsx](file:///d:/Projects/StockPile/frontend/components/auth/AuthContext.tsx), [frontend/components/charts/PriceChart.tsx](file:///d:/Projects/StockPile/frontend/components/charts/PriceChart.tsx), [frontend/components/layout/AppShell.tsx](file:///d:/Projects/StockPile/frontend/components/layout/AppShell.tsx), [frontend/app/login/page.tsx](file:///d:/Projects/StockPile/frontend/app/login/page.tsx), [frontend/app/register/page.tsx](file:///d:/Projects/StockPile/frontend/app/register/page.tsx), [frontend/.eslintrc.json](file:///d:/Projects/StockPile/frontend/.eslintrc.json), [frontend/tsconfig.test.json](file:///d:/Projects/StockPile/frontend/tsconfig.test.json), [frontend/tests/frontend.test.ts](file:///d:/Projects/StockPile/frontend/tests/frontend.test.ts), [tests/test_stage06_auth_and_market.py](file:///d:/Projects/StockPile/tests/test_stage06_auth_and_market.py), [docs/PHASE0_STAGE_0_6_REPORT.md](file:///d:/Projects/StockPile/docs/PHASE0_STAGE_0_6_REPORT.md)
- **Modified:** [backend/requirements.txt](file:///d:/Projects/StockPile/backend/requirements.txt), [backend/app/core/security.py](file:///d:/Projects/StockPile/backend/app/core/security.py), [backend/app/api/auth.py](file:///d:/Projects/StockPile/backend/app/api/auth.py), [backend/app/api/market.py](file:///d:/Projects/StockPile/backend/app/api/market.py), [backend/app/api/endpoints.py](file:///d:/Projects/StockPile/backend/app/api/endpoints.py), [backend/app/api/schemas.py](file:///d:/Projects/StockPile/backend/app/api/schemas.py), [backend/app/main.py](file:///d:/Projects/StockPile/backend/app/main.py), [.env.example](file:///d:/Projects/StockPile/.env.example), [.gitignore](file:///d:/Projects/StockPile/.gitignore), [docker-compose.yml](file:///d:/Projects/StockPile/docker-compose.yml), [frontend/package.json](file:///d:/Projects/StockPile/frontend/package.json), [frontend/next.config.js](file:///d:/Projects/StockPile/frontend/next.config.js), [frontend/services/api.ts](file:///d:/Projects/StockPile/frontend/services/api.ts), [frontend/components/layout/Sidebar.tsx](file:///d:/Projects/StockPile/frontend/components/layout/Sidebar.tsx), [frontend/app/layout.tsx](file:///d:/Projects/StockPile/frontend/app/layout.tsx), [frontend/app/page.tsx](file:///d:/Projects/StockPile/frontend/app/page.tsx), [frontend/app/market-scanner/page.tsx](file:///d:/Projects/StockPile/frontend/app/market-scanner/page.tsx), [frontend/app/stock-analysis/page.tsx](file:///d:/Projects/StockPile/frontend/app/stock-analysis/page.tsx), [frontend/app/portfolio/page.tsx](file:///d:/Projects/StockPile/frontend/app/portfolio/page.tsx), [frontend/app/approvals/page.tsx](file:///d:/Projects/StockPile/frontend/app/approvals/page.tsx), [frontend/app/risk-centre/page.tsx](file:///d:/Projects/StockPile/frontend/app/risk-centre/page.tsx), [frontend/app/assistant/page.tsx](file:///d:/Projects/StockPile/frontend/app/assistant/page.tsx), [docs/PROJECT_STATE.md](file:///d:/Projects/StockPile/docs/PROJECT_STATE.md), [docs/TODO.md](file:///d:/Projects/StockPile/docs/TODO.md), [docs/DECISIONS.md](file:///d:/Projects/StockPile/docs/DECISIONS.md)

---

## 6. Remaining Limitations & Next Stage Scope

- **Docker Container Build/Boot Smoke Check (Environment Limitation):** The `docker` CLI/daemon is unavailable on this Windows host (`CommandNotFoundException`), so container build/boot validation was not executed and remains deferred until an environment with Docker Engine is used.
- **ML Runtime Predictions (`ml_score = None`, `P2`):** Live predictions remain `None` until multi-stock trained model artifacts are trained, validated out-of-sample, and promoted.
- **Stage 0.7 (Next):** Clean-DB-to-UI end-to-end acceptance run (running live FastAPI + Next.js with synthetic/ingested market data to exercise every workflow interactively) and producing `docs/PHASE0_ACCEPTANCE_REPORT.md`.
- **P3 Security & Ops Backlog:** Env-based CORS origin restriction for non-local deployments and auth/API rate limiting remain queued in `P3`.
