# StockPile — Repository Instructions

StockPile (formerly referenced in early scaffolding as ArthNex AI) is an Indian equity (NSE/BSE) investment intelligence and research platform with human-approved paper trading (`INR 5,000` initial capital, `PAPER` mode enforced).

## Workspace Map

- `backend/app/` — FastAPI API, SQLAlchemy 2.0 ORM (`database/models/`), data providers & loaders (`data/`), analysis engines (`engines/`), portfolio/paper broker (`portfolio/`), Alembic (`backend/migrations/`).
- `frontend/` — Next.js 15, TypeScript, Tailwind CSS dark terminal UI (`app/`, `components/`, `services/`).
- `ml/` — Point-in-time feature builder (`features/`) and XGBoost/Random Forest trainer (`training/`).
- `tests/` — Pytest unit and validation suites.
- `docs/` — Source-of-truth state, architecture, decisions, methodology, risk policy, and backlog.
- `.agents/` — Workspace rules (`rules/`), on-demand skills (`skills/`), specialist agents (`agents/`), lifecycle hooks (`hooks.json`), and MCP template (`mcp_config.json`).

## Session Start & Conventions

1. Check [docs/PROJECT_STATE.md](./docs/PROJECT_STATE.md) and [docs/TODO.md](./docs/TODO.md) before modifying code.
2. Follow the permanent constraints in `.agents/rules/`.
3. Load `.agents/skills/<domain>/SKILL.md` only when a task enters that domain.
4. Run Python modules/tests from the repository root (`python -m pytest`) so `backend.*` imports resolve.
