"""
ArthNex AI — FastAPI Application Entry Point

AI-Powered Investment Intelligence Platform for Indian Equity Markets
"""
from __future__ import annotations

from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.app.api.analysis import router as analysis_router
from backend.app.api.auth import router as auth_router
from backend.app.api.backtests import router as backtest_router
from backend.app.api.data import router as data_router
from backend.app.api.endpoints import (
    assistant_router,
    risk_router,
    scanner_router,
    watchlist_router,
)
from backend.app.api.market import router as market_router
from backend.app.api.portfolio import router as portfolio_router
from backend.app.api.proposals import router as proposals_router
from backend.app.config import settings

# ── Structured Logging ────────────────────────────────────────────
structlog.configure(
    processors=[
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.dev.ConsoleRenderer() if settings.debug else structlog.processors.JSONRenderer(),
    ],
    wrapper_class=structlog.stdlib.BoundLogger,
    context_class=dict,
    logger_factory=structlog.stdlib.LoggerFactory(),
)

logger = structlog.get_logger()


# ── Lifespan ──────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("StockPile starting", mode=settings.trading_mode.value, env=settings.app_env.value)
    yield
    logger.info("StockPile shutting down")


# ── App ───────────────────────────────────────────────────────────
app = FastAPI(
    title="StockPile",
    description=(
        "Indian Equity Investment Intelligence & Research Platform "
        "with human-approved PAPER trading."
    ),
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# ── CORS ──────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Global Exception Handler ─────────────────────────────────────
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error("Unhandled exception", error=str(exc), path=request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error. This has been logged."},
    )


# ── Health Check ──────────────────────────────────────────────────
@app.get("/health", tags=["System"])
async def health_check():
    return {
        "status": "ok",
        "version": "0.1.0",
        "trading_mode": settings.trading_mode.value,
        "app": settings.app_name,
    }


@app.get("/", tags=["System"])
async def root():
    return {
        "name": "StockPile",
        "version": "0.1.0",
        "description": "Indian Equity Investment Intelligence & Research Platform",
        "docs": "/docs",
        "health": "/health",
    }


# ── Register Routers ─────────────────────────────────────────────
API_PREFIX = settings.api_prefix

app.include_router(auth_router, prefix=API_PREFIX)
app.include_router(data_router, prefix=API_PREFIX)
app.include_router(market_router, prefix=API_PREFIX)
app.include_router(analysis_router, prefix=API_PREFIX)
app.include_router(portfolio_router, prefix=API_PREFIX)
app.include_router(proposals_router, prefix=API_PREFIX)
app.include_router(scanner_router, prefix=API_PREFIX)
app.include_router(risk_router, prefix=API_PREFIX)
app.include_router(watchlist_router, prefix=API_PREFIX)
app.include_router(backtest_router, prefix=API_PREFIX)
app.include_router(assistant_router, prefix=API_PREFIX)
