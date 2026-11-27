---
name: financial-ui
description: >-
  Dark financial-terminal Next.js/TypeScript UI engineering covering stock
  analysis views, market scanners, portfolio/risk dashboards, trade approval
  workflows, and TradingView Lightweight Charts. Activate when creating or
  updating frontend pages, API client hooks, or financial UI states.
---

# Financial UI Specialist

Build an accurate, high-density dark financial-terminal interface backed strictly by real backend API state.

## Scope & Existing Modules

- `frontend/app/`: `page.tsx`, `market-scanner/`, `stock-analysis/`, `portfolio/`, `risk-centre/`, `approvals/`, `assistant/`.
- [Sidebar.tsx](../../frontend/components/layout/Sidebar.tsx), [api.ts](../../frontend/services/api.ts), [tailwind.config.js](../../frontend/tailwind.config.js).

## Execution Requirements

1. **Honest Data States:** Never display fabricated prices or static numbers as live backend output; clearly separate loading, empty, error, stale-data, historical, and `PAPER` simulated states.
2. **Contract Consistency:** Match TypeScript types, HTTP methods, and auth headers cleanly to `backend/app/api/` schemas and routes (e.g., JWT Bearer token via `ApiClient`).
3. **Financial Presentation:** Use tabular/monospace alignment for prices, percentages, and scores; render explicit risk warnings, evidence breakdowns, and `PAPER` mode indicators.
4. **Verification:** Run TypeScript (`npx tsc --noEmit`), ESLint (`npm run lint`), and production build checks (`npm run build`) when dependencies are installed.
