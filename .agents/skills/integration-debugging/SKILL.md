---
name: integration-debugging
description: >-
  Cross-layer interface debugging across SQLAlchemy ORM models, domain engines,
  FastAPI routers, Docker configurations, and Next.js TypeScript clients.
  Activate when fixing integration bugs, schema/caller mismatches, import path
  failures, or end-to-end API/UI contract breaks.
---

# Integration Debugging Specialist

Diagnose and fix boundary mismatches cleanly without rewriting unrelated modules.

## Target Boundaries in StockPile

1. **ORM ↔ Loaders/Services:** Verify exact column names, nullability, string lengths (`ISIN` 12 chars), and SQLAlchemy `Enum` members (`Exchange`, `MarketCapCategory`, `Decision`, `ProposalStatus`) before inserting or migrating.
2. **Engines ↔ API Routers:** Verify method signatures, input container types (e.g., `list[dict]` vs. `dict`), dataclass/Pydantic attribute names, and canonical `AnalysisResult` serialization in [analysis.py](../../backend/app/api/analysis.py).
3. **API ↔ Frontend UI:** Verify HTTP verbs, URL paths (`/api/v1/scanner/run` `POST` vs. `GET`), query/body payloads, `Authorization: Bearer` headers via [api.ts](../../frontend/services/api.ts), and JSX rendering of structured `evidence`/`warnings` objects.
4. **Packaging & Runtime:** Verify `WORKDIR`, `PYTHONPATH`, and entrypoints (`backend.app.main:app`) in [docker-compose.yml](../../docker-compose.yml), [backend/Dockerfile](../../backend/Dockerfile), and [frontend/Dockerfile](../../frontend/Dockerfile).

## Workflow

1. Inspect both sides (producer and consumer) of the failing boundary.
2. Reproduce the mismatch with a minimal test or command before editing.
3. Implement the smallest typed adapter or contract fix.
4. Add a targeted regression test and verify zero regressions across callers.
