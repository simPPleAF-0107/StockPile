# Phase 0 Stage 0.7 Report — End-to-End Acceptance & System Validation

**Date:** 2026-11-28  
**Scope:** Workstreams `0.7.1–0.7.8` — Clean-DB empty-to-head migrations, multi-process live Uvicorn + Next.js E2E acceptance suite, interactive browser UI walkthrough, Stage 0.7 bug discovery & hardening, independent QA/security audit, and Phase 0 exit readiness assessment.  
**Independent QA Verdict:** **`APPROVED`** (`qa-security-engineer`, `0` `CRITICAL`/`HIGH` findings)

---

## 1. Executive Summary & Invariant Enforcement

Stage 0.7 validated StockPile end-to-end as a live multi-process web system (**PostgreSQL 18.6 -> FastAPI/Uvicorn -> Next.js 15 runtime proxy -> Chromium browser UI**), moving beyond mocked unit suites and single-process ASGI tests.

All non-negotiable financial-integrity and safety constraints held throughout automated and interactive runs:
- **Trading Mode & Capital:** `TRADING_MODE=PAPER` enforced (`Settings(trading_mode="LIVE")` raises Pydantic `ValidationError`); default initial capital `INR 5,000`.
- **ML & External Data Discipline:** `ml/` and Stage 0.3 engines remain unmodified (`ml_score = None` in live scoring); `analysis_allow_provider_fallback = False` by default and blocked unconditionally in `Environment.PRODUCTION`; missing instruments fail with `404` and incomplete fundamentals surface honest `INSUFFICIENT_EVIDENCE`.
- **Database Isolation:** Local PostgreSQL role `stockpile` lacks `CREATEDB`, so empty-to-head migration and live acceptance runs targeted `stockpile_test_db`. Post-run verification confirmed `0` leftover rows across all `24` domain tables in both `stockpile_db` and `stockpile_test_db` (`2503e1eb9769 (head)`), while `stockpile` and `munchly` remained untouched.
- **Docker Host Limitation (Explicitly Unverified):** `docker` CLI/daemon is absent on this Windows host (`Get-Command docker` unavailable), so containerized build and Compose boot remain unverified on Docker and are separated from host-verified local validation.

---

## 2. Clean-Database Migration & Test Taxonomy (`Workstream 0.7.1`)

### 2.1 Empty-to-Head Alembic Chain (`stockpile_test_db`)
Using `ALEMBIC_DATABASE_URL="postgresql+psycopg2://stockpile:stockpile@127.0.0.1:5432/stockpile_test_db"`:
1. `alembic downgrade base` -> stripped schema cleanly down to `['alembic_version']` (all enum types dropped).
2. `alembic upgrade 52711de87331` -> `alembic upgrade 2503e1eb9769` -> clean sequential head migration.
3. `alembic current` -> `2503e1eb9769 (head)`.
4. `alembic check` -> `No new upgrade operations detected.` (`25` tables: `alembic_version` + `24` domain tables).

### 2.2 Test Suite Stratification

| Layer | Suite / Target | Count | Coverage |
| :--- | :--- | :---: | :--- |
| Frontend Unit & Hygiene | [frontend.test.ts](file:///d:/Projects/StockPile/frontend/tests/frontend.test.ts) | `8` | `ApiClient` memory tokens, single-flight refresh, `Idempotency-Key`, `422` extraction, formatting, redirect sanitization, zero `localStorage`/`sessionStorage`, Stage 0.7 proxy path/header/redirect guards |
| Stage 0.2–0.3 Engine, Validation & DB Suites | `tests/test_{fundamental,technical,quant,risk,ingestion,ml}*.py` | `130` | `FundamentalAnalyzer` (`27`), `TechnicalAnalyzer` (`28`), `RiskEngine` & gates (`38`), `Quant`/`Scoring` (`16`), `Ingestion`/DB models (`12`), `ML` features/splits (`9`, excl. trainer) |
| Stage 0.4–0.6 ASGI & DB Integration | [test_analysis_integration.py](file:///d:/Projects/StockPile/tests/test_analysis_integration.py), [test_paper_trading_and_stage05.py](file:///d:/Projects/StockPile/tests/test_paper_trading_and_stage05.py), [test_stage06_auth_and_market.py](file:///d:/Projects/StockPile/tests/test_stage06_auth_and_market.py) | `15` | Canonical `AnalysisResult`, DB persistence, `ROUND_HALF_UP` Decimal fees, `FOR UPDATE` locks, Argon2id/bcrypt migration, cookie refresh, instrument search |
| Stage 0.7 Live Multi-Process TCP E2E | [test_stage07_e2e_acceptance.py](file:///d:/Projects/StockPile/tests/test_stage07_e2e_acceptance.py) | `2` | `LIVE` rejection & `PRODUCTION` fallback guard + full live `uvicorn` (`API`) & `next start` (`web`) TCP journeys against PostgreSQL |
| Separate ML Trainer Suite | `ml/tests/test_trainer.py` (from Stage 0.3, `ml/` unchanged) | `8` | Verified in disposable `%TEMP%\stockpile-ml-venv` (`8 passed in 10.05s`) |
| **Core `pytest tests/ -v` Total** | `tests/` (`test_stage06_auth_and_market.py`: `3`, `test_paper_trading_and_stage05.py`: `6`, `test_analysis_integration.py`: `6`, Stage 0.2–0.3 suites: `130`, `test_stage07_e2e_acceptance.py`: `2`) | **`147`** | **Zero skipped, zero failed** |

---

## 3. Critical Issues Discovered & Resolved During Live E2E (`Workstreams 0.7.2–0.7.4`)

Live multi-process execution uncovered two defects invisible to mocked ASGI or static checks:

1. **Next.js Static `rewrites()` Redirect Loop & Build-Time URL Baking (`CRITICAL` Live Proxy Defect Fixed):**
   - **Symptom:** Requests through `next start` to FastAPI trailing-slash routes (e.g. `/api/v1/portfolios/`) entered a `308`/`307` redirect loop because Next.js stripped trailing slashes before `rewrites()` ran, while static `next.config.js` `rewrites()` also embedded `BACKEND_INTERNAL_URL` inside `.next/routes-manifest.json` at `npm run build` time instead of reading runtime env vars.
   - **Resolution (`ADR-014`):** Configured `skipTrailingSlashRedirect: true` alongside `output: 'standalone'` in [next.config.js](file:///d:/Projects/StockPile/frontend/next.config.js), removed static `rewrites()`, and added a runtime Next.js App Router proxy ([route.ts](file:///d:/Projects/StockPile/frontend/app/api/[...path]/route.ts)) backed by pure helper module [proxy.ts](file:///d:/Projects/StockPile/frontend/lib/proxy.ts) enforcing:
     * Strict path allow-listing (`^/api/v1(?:\/.*)?$` verified before and after URL resolution), rejecting `/api/openapi.json`, `//`, `..`, `\`, `%2e`/`%5c`/`%00`, `@`, and control characters with `400`.
     * Validated `http:`/`https:` origin-only `BACKEND_INTERNAL_URL` (`resolveBackendOrigin`, default `http://127.0.0.1:8000`) with sanitized `500`/`502` responses.
     * Static plus dynamic `Connection` hop-by-hop header stripping (`extractConnectionHeaderNames`), `content-encoding` removal, multi-value `Set-Cookie` forwarding via `getSetCookie()`, internal `Location` origin stripping (`rewriteRedirectLocation`), and `null` body responses on `204`/`205`/`304`/`HEAD` (`isNullBodyStatus`).
2. **JWT Same-Second Token Collision (`MEDIUM` Session Defect Fixed):**
   - **Symptom:** Calling `/auth/register` or `/auth/login` immediately followed by `/auth/refresh` within the same Unix second minted identical HS256 JWT strings because `payload` only carried `sub`, second-granularity `exp`, and `type`.
   - **Resolution:** Added `"jti": str(uuid4())` to both `create_access_token` and `create_refresh_token` in [security.py](file:///d:/Projects/StockPile/backend/app/core/security.py).

---

## 4. End-to-End Acceptance & Interactive Browser Evidence (`Workstreams 0.7.5–0.7.6`)

### 4.1 Automated Live Multi-Process Suite ([test_stage07_e2e_acceptance.py](file:///d:/Projects/StockPile/tests/test_stage07_e2e_acceptance.py))
Seeds strictly labelled synthetic NSE/BSE equity and index rows (`SYNTH_SOURCE = "synthetic_stage07_acceptance"`, `IN9999S...` ISINs, `source_url = "synthetic://stage07-acceptance"`) covering `SYNTH_INFY` (`NSE`), `SYNTH_TCS` (`NSE`), `SYNTH_BSEEQ` (`BSE`), `SYNTH_NODATA` (`0` fundamental rows), `SYNTH_THIN` (`10` OHLCV bars), and `220` `NIFTY 50` / `SENSEX` sessions, then boots real TCP `uvicorn` and `next start`:
- Verifies all `9` SSR routes (`/login`, `/register`, `/`, `/market-scanner`, `/stock-analysis`, `/portfolio`, `/approvals`, `/risk-centre`, `/assistant`) return `200`, `"StockPile"` branding, and zero `"ArthNex AI"` text.
- Verifies proxy prefix/traversal rejection (`400` on `/api/openapi.json` and `/api/v1/%2e%2e/docs`).
- Verifies unauthenticated API denial (`401`/`403`), `100+`-char passphrase Argon2id registration (`$argon2id$`), `HttpOnly; SameSite=Lax` cookie-only refresh across Next.js without Bearer token, transparent legacy `$2*$` bcrypt login upgrade to `$argon2id$`, and `/auth/logout` cookie clearing followed by `401`.
- Verifies `/market/overview` (`postgresql`, zero warnings), `/market/instruments?query=SYNTH_`, DB-persisted analysis on `SYNTH_INFY`/`SYNTH_BSEEQ` (`ml_score = None`), honest `INSUFFICIENT_EVIDENCE` (`fundamental_score = None`, `periods = 0`) on `SYNTH_NODATA`, `404` on unknown symbol `NOT_IN_DB_XYZ`, and `/scanner/run` (`BSE` preserved, invalid `sort_by` -> `422`).
- Verifies `INR 5,000` `PAPER` portfolio creation, fractional-share rejection (`422`), BUY (`stamp_duty > 0`, `total_charges > 0`), `Idempotency-Key` replay (`idempotent_replay = True`), cross-proposal key reuse conflict (`409`), concurrent HTTP `asyncio.gather` double-approval race yielding `[200, 409]`, partial + final SELL (`stt > 0`), and exact closed-ledger identity `abs((cash_final - 5000.00) - rpnl_total) <= 0.01`.
- Verifies invested `/risk/portfolio/{pid}` (`cash_yield_assumed = 0.0`, `beta_vs_nifty` non-null) and `-10%` `/risk/stress-test` (`estimated_impact_inr < 0.0`), triggers `3` hard `422` RiskEngine vetoes (`<20`-day ADV, `>20%` single-stock cap, `>35%` IT sector cap) with `>= 3` persisted `RISK_GATE_REJECTED` `AuditLog` entries, and confirms cross-user `404` IDOR isolation across private endpoints.

### 4.2 Interactive Browser UI Walkthrough
Executed `12` interactive Chromium workflows against live `uvicorn` (`127.0.0.1:18000`) and `next start` (`127.0.0.1:13000`) with `0` browser console errors (`BROWSER_HOST_FACTS` origin verified at `http://127.0.0.1:13000`, artifact [final_step_59.png](file:///C:/Users/lenovo/.gemini/antigravity/brain/6df8a704-a826-4242-8fac-9193394316ca/browser_evidence/d9e839d5-5d47-4c88-95d6-20805d8d46dc/final_step_59.png)):
1. Unauthenticated `/` redirect -> `/login`; registration (`stage07_ui@stockpile.com`) -> `/` Overview (`NIFTY 50 23,831.00`, `SENSEX 77,931.00`, `Source: postgresql`, `PAPER MODE ONLY`).
2. Full page reload retaining session via `HttpOnly` refresh cookie (absence of `localStorage`/`sessionStorage` token storage independently enforced statically in [frontend.test.ts](file:///d:/Projects/StockPile/frontend/tests/frontend.test.ts)).
3. `₹5,000` `PAPER` portfolio creation; `SYNTH_NODATA` showing `INSUFFICIENT EVIDENCE` (`Piotroski F-Score: —`); `SYNTH_INFY` showing `BUY 69.0/100`, `ML Model: —`, `220 sessions` TradingView OHLC canvas, `11 Supporting Evidence` items, and `Thesis Invalidation Conditions`.
4. `/market-scanner` click-through -> BUY `7` shares (`Fill ₹134.7073`, `Charges ₹0.180944`, `Net ₹943.13`, `Cash ₹4,056.87`) -> partial SELL `3` (`Cash ₹4,460.17`, `P&L -₹0.90`) -> full SELL `4` (`Cash ₹4,997.90`, `P&L -₹1.20`), reconciling `Realized P&L -₹2.10`, `Holdings (0)`, `Paper Orders (3)`, and `Executed Trades (3)` with 6-decimal statutory breakdown.
5. Re-entry BUY `7` -> prohibited `10`-share BUY rejected cleanly (`422`: single-stock `45.8% > 20%` and sector `45.8% > 35%`) -> `/risk-centre` (`Max / Current Drawdown -0.81% / -0.25%`, `VaR 95% ₹33.17`, `Sharpe/Sortino 0.34/0.38`, `Open Positions 1`, `-10%` stress test `Estimated Impact: -₹17.91 (-0.36%)`, `Stressed Value: ₹4,979.34`, `Beta Used: 0.190`) -> `Sign Out` + `/portfolio` -> `/login` redirect.

---

## 5. Final Verification Results (Post-Final-Edit + Independent QA Run)

| Verification Check | Directory | Exit | Exact Observed Result |
| :--- | :--- | :---: | :--- |
| `npx tsc --noEmit` | `frontend/` | `0` | Typecheck clean (`0` errors) |
| `npm run lint` | `frontend/` | `0` | `✔ No ESLint warnings or errors` |
| `npm test` | `frontend/` | `0` | `# tests 8`, `# suites 2`, `# pass 8`, `# fail 0`, `# skipped 0` |
| `npm run build` | `frontend/` | `0` | `12/12` routes (`ƒ /api/[...path]` dynamic, `10` UI routes + `/_not-found` static `○`) |
| `ruff check` (Stage 0.7 / modified files) | root | `0` | `All checks passed!` (`backend/app/core/security.py`, `config.py`, `main.py`, `tests/test_stage07_e2e_acceptance.py`) |
| `ruff check backend tests` (entire tree) | root | `1` | `Found 70 errors.` (all pre-existing debt in untouched scaffolding; `0` errors in `tests/` and Stage 0.7 modules) |
| `mypy --explicit-package-bases --follow-imports=silent` (`6` modules) | root | `0` | `Success: no issues found in 6 source files` |
| `python -m compileall -q backend ml tests` | root | `0` | Bytecode compilation clean |
| `pytest tests/ -v` | root | `0` | **`147 passed in 13.08s`** (`0` failed, `0` skipped — QA run; `13.11s` prior run) |
| `alembic -c backend/alembic.ini current` & `check` (`stockpile_test_db`) | root | `0` | `2503e1eb9769 (head)`; `No new upgrade operations detected.` |
| PostgreSQL `24`-domain-table leakage audit | root | `0` | `stockpile_db`: `24` tables, `non_zero={}`; `stockpile_test_db`: `24` tables, `non_zero={}`; `['munchly', 'stockpile', 'stockpile_db', 'stockpile_test_db']` intact |
| `Get-Command docker` | root | `1` | Docker CLI/daemon unavailable on Windows host |

---

## 6. Security, Infrastructure & Release-Readiness Findings (`qa-security-engineer`)

Independent QA returned **`APPROVED`** (`0` `CRITICAL`/`HIGH` defects in Stage 0.7 deliverables) and documented these non-blocking findings, host limitations, and `P3` items:

### 6.1 `MEDIUM` Findings (Pre-Existing Infra / Legacy Debt)
1. **`docker-compose.yml` frontend command/volume mismatch ([docker-compose.yml](file:///d:/Projects/StockPile/docker-compose.yml#L61-L71) vs [frontend/Dockerfile](file:///d:/Projects/StockPile/frontend/Dockerfile#L20-L37)):** `frontend/Dockerfile` builds a production standalone image containing only `.next/standalone`, `.next/static`, and `public` (`CMD ["node", "server.js"]`), whereas `docker-compose.yml` mounts `./frontend:/app`, shadows `/app/node_modules`, and overrides `command: npm run dev`. On a clean Docker host, either run `node server.js` without the source overlay or define a `deps`/dev target in `frontend/Dockerfile` (cannot verify live until Docker is available).
2. **Pre-existing `ruff check backend tests` debt (`70` errors):** Pre-existing scaffolding files under `backend/app/api/__init__.py`, `core/`, `data/providers/`, `database/`, `engines/{quant,risk,scoring,sentiment}/`, and `portfolio/__init__.py` carry untouched `I001`/`F401`/`UP007`/`UP017` lint items left untouched outside Stage 0.7 scope.

### 6.2 `LOW` & `INFO` Observations
- **`backend/Dockerfile` & `.dockerignore` ([backend/Dockerfile](file:///d:/Projects/StockPile/backend/Dockerfile#L1-L24)):** Uses `FROM python:3.11-slim` (matching `pyproject.toml`, whereas `.agents/rules/01-engineering-standards.md` lists `3.12+`), lacks a root `.dockerignore` (preventing `.venv`/`__pycache__` context bloat), lacks container `HEALTHCHECK`, and `docker-compose.yml:52` runs `--reload` (dev setting).
- **Proxy minor hardenings ([proxy.ts](file:///d:/Projects/StockPile/frontend/lib/proxy.ts#L79-L89), [route.ts](file:///d:/Projects/StockPile/frontend/app/api/[...path]/route.ts#L36-L41)):** `rewriteRedirectLocation` returns `'//...'` if internal FastAPI ever emitted an anomalous `//host` location header, and `fetch()` has no explicit `AbortSignal.timeout(...)`.
- **Minor Risk Centre visual detail & test teardown order:** Risk Centre stress-test card wrapped `-` onto the line above `₹17.91` inside its grid cell; `test_stage07_e2e_acceptance.py` spawns `api_proc`/`web_proc` before entering `try: ... finally:`.
- **Tracked `P3` Hardening Remainders ([main.py](file:///d:/Projects/StockPile/backend/app/main.py#L64-L78), [TODO.md](file:///d:/Projects/StockPile/docs/TODO.md#L59)):** CORS origins remain hardcoded to `http://localhost:3000` and `http://127.0.0.1:3000` with wildcard methods/headers; API/auth rate limiting is absent; `/docs` and `/redoc` remain enabled unconditionally; and `Environment.PRODUCTION` requires HTTPS termination so `Secure` refresh cookies operate properly.

### 6.3 Reproducible Container Validation Commands (For a Docker-Enabled Host)
Before deploying via containers, run on a Docker host after resolving the `docker-compose.yml` frontend overlay:
```bash
docker compose build --no-cache backend frontend
docker compose up -d db redis
docker compose run --rm backend alembic -c backend/alembic.ini upgrade head
docker compose up -d backend frontend
docker compose ps
```

### 6.4 Release-Readiness Verdict (`P2` vs `P3`)
- **Ready for Phase 0 Sign-Off & `P2` Research Development:** Single-user/local development `PAPER` mode workflows—clean migrations, Argon2id/cookie auth, DB-only market/analysis intelligence, `INR 5,000` human-approved `PaperBroker` execution, hard `RiskEngine` vetoes, and UI screens—are verified and cohesive.
- **Not Production-Ready for Public Multi-Tenant Deployment Until `P3` Completes:** Env-configured strict CORS, API/auth rate limiting, HTTPS proxy/cookie validation, Docker Compose + `.dockerignore` build verification, official exchange feed licensing/ingestion, and regulatory/broker review remain strict prerequisites before any multi-user public hosting or future live mode consideration.

---

## 7. Files Created or Modified in Stage 0.7

| File | Purpose |
| :--- | :--- |
| [frontend/lib/proxy.ts](file:///d:/Projects/StockPile/frontend/lib/proxy.ts) | Strict runtime API proxy URL validation, `/api/v1` gate, dynamic `Connection` hop-by-hop parsing, redirect stripping, null-body detection |
| [frontend/app/api/[...path]/route.ts](file:///d:/Projects/StockPile/frontend/app/api/[...path]/route.ts) | Runtime App Router `/api/[...path]` proxy reading `BACKEND_INTERNAL_URL`, preserving trailing slashes & `Set-Cookie` headers |
| [frontend/next.config.js](file:///d:/Projects/StockPile/frontend/next.config.js) | Added `skipTrailingSlashRedirect: true` alongside `output: 'standalone'`, removed static build-time `rewrites()` |
| [frontend/tsconfig.test.json](file:///d:/Projects/StockPile/frontend/tsconfig.test.json) & [frontend/tests/frontend.test.ts](file:///d:/Projects/StockPile/frontend/tests/frontend.test.ts) | Added `lib/proxy.ts` compilation and proxy unit test #5 (`8/8` passing) |
| [backend/app/core/security.py](file:///d:/Projects/StockPile/backend/app/core/security.py) | Added `jti` (`uuid4()`) claim to `create_access_token` & `create_refresh_token` |
| [tests/test_stage07_e2e_acceptance.py](file:///d:/Projects/StockPile/tests/test_stage07_e2e_acceptance.py) | Multi-process `uvicorn` + `next start` + PostgreSQL live acceptance suite (`2` tests) |
| [docs/DECISIONS.md](file:///d:/Projects/StockPile/docs/DECISIONS.md), [docs/PROJECT_STATE.md](file:///d:/Projects/StockPile/docs/PROJECT_STATE.md), [docs/TODO.md](file:///d:/Projects/StockPile/docs/TODO.md) | Appended `ADR-014`, updated Phase 0 completion status and `TODO.md` |
