---
trigger: always_on
---

# Security and Reliability Standards

## Application & Database Security

- Target **Argon2id** for production password hashing (documenting migration path from current `bcrypt`), validate all external inputs with Pydantic schemas, and use parameterized SQLAlchemy queries exclusively.
- Enforce authentication and user-ownership checks (`get_current_user` + owner filters) on every protected resource.
- Never hardcode secrets, commit `.env`/keys, or expose private API credentials in frontend code. Apply strict CORS origins and HTTPS in non-local deployments; pin and audit dependencies.
- Use Alembic migrations for schema changes with foreign-key constraints, indexes, transactional boundaries, and tested backup/restore procedures.

## API & Trading Reliability

- Define explicit request/response schemas, meaningful HTTP status codes, pagination on list endpoints, timeouts/controlled retries on external fetches, and idempotency keys for order operations.
- Enforce `PAPER` execution mode with live trading disabled, duplicate-order protection, no blind retries on uncertain execution, broker state reconciliation, explicit approval, and a portfolio drawdown kill switch.

## Code Quality & Completion

- Do not silently swallow exceptions; log errors cleanly with structured logging (`structlog`) and never log passwords, JWTs, or API keys.
- Code is only complete once implemented, integrated across callers, covered by unit/integration tests, and verified by execution.
