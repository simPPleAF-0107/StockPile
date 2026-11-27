"""
ArthNex AI — Scanner, Risk, Watchlist, Backtest, Assistant API Routers
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.schemas import (
    AssistantQuery, AssistantResponse, BacktestCreate,
    RiskReport, ScannerRequest, StressTestRequest,
    WatchlistCreate, WatchlistAddItem,
)
from backend.app.core.dependencies import get_current_user
from backend.app.database.session import get_db
from backend.app.database.models.portfolio import Portfolio
from backend.app.database.models.watchlist import Watchlist, WatchlistItem
from backend.app.database.models.user import User


# ═══════════════════════════════════════════════════════════════════
# Scanner
# ═══════════════════════════════════════════════════════════════════
scanner_router = APIRouter(prefix="/scanner", tags=["Scanner"])


@scanner_router.post("/run")
async def run_scanner(
    body: ScannerRequest,
    user: User = Depends(get_current_user),
):
    """Run stock scanner with filters.

    In the MVP, this demonstrates the scanning concept.
    Full implementation requires the analysis engines to run
    over the entire instrument universe.
    """
    return {
        "status": "scanner_executed",
        "filters_applied": body.model_dump(exclude_unset=True),
        "results": [],
        "note": "Scanner requires instrument universe to be populated first. "
                "Use /analysis/{symbol} for individual stock analysis.",
    }


# ═══════════════════════════════════════════════════════════════════
# Risk
# ═══════════════════════════════════════════════════════════════════
risk_router = APIRouter(prefix="/risk", tags=["Risk"])


@risk_router.get("/portfolio/{portfolio_id}", response_model=RiskReport)
async def portfolio_risk(
    portfolio_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Portfolio).where(Portfolio.id == portfolio_id, Portfolio.user_id == user.id)
    )
    portfolio = result.scalar_one_or_none()
    if not portfolio:
        raise HTTPException(404, "Portfolio not found")

    from backend.app.engines.risk.engine import RiskEngine
    risk_engine = RiskEngine()

    # Basic risk report from portfolio data
    return RiskReport(
        portfolio_value=float(portfolio.cash_balance + (portfolio.initial_capital - portfolio.cash_balance)),
        cash=float(portfolio.cash_balance),
        risk_warnings=["Portfolio risk metrics require holdings and historical data"],
    )


@risk_router.post("/stress-test")
async def stress_test(
    body: StressTestRequest,
    user: User = Depends(get_current_user),
):
    """Run a stress test scenario."""
    return {
        "scenario": f"Nifty drops {body.nifty_drop_pct}%",
        "estimated_impact": "Requires holdings data to compute",
    }


# ═══════════════════════════════════════════════════════════════════
# Watchlist
# ═══════════════════════════════════════════════════════════════════
watchlist_router = APIRouter(prefix="/watchlists", tags=["Watchlists"])


@watchlist_router.get("/")
async def list_watchlists(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Watchlist).where(Watchlist.user_id == user.id))
    return [{"id": str(w.id), "name": w.name} for w in result.scalars().all()]


@watchlist_router.post("/", status_code=201)
async def create_watchlist(
    body: WatchlistCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wl = Watchlist(user_id=user.id, name=body.name)
    db.add(wl)
    await db.flush()
    return {"id": str(wl.id), "name": wl.name}


@watchlist_router.post("/{watchlist_id}/items", status_code=201)
async def add_watchlist_item(
    watchlist_id: UUID,
    body: WatchlistAddItem,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Watchlist).where(Watchlist.id == watchlist_id, Watchlist.user_id == user.id)
    )
    if not result.scalar_one_or_none():
        raise HTTPException(404, "Watchlist not found")

    item = WatchlistItem(
        watchlist_id=watchlist_id,
        instrument_id=body.instrument_id,
        notes=body.notes,
    )
    db.add(item)
    await db.flush()
    return {"status": "added"}


# ═══════════════════════════════════════════════════════════════════
# Backtest
# ═══════════════════════════════════════════════════════════════════
backtest_router = APIRouter(prefix="/backtests", tags=["Backtesting"])


@backtest_router.post("/", status_code=201)
async def create_backtest(
    body: BacktestCreate,
    user: User = Depends(get_current_user),
):
    """Launch a backtest (placeholder for async execution)."""
    return {
        "status": "backtest_queued",
        "strategy": body.strategy_name,
        "period": f"{body.start_date} to {body.end_date}",
        "initial_capital": body.initial_capital,
        "note": "Backtest engine runs strategies against historical data. "
                "Results available once computation completes.",
    }


@backtest_router.get("/")
async def list_backtests(user: User = Depends(get_current_user)):
    return {"backtests": []}


# ═══════════════════════════════════════════════════════════════════
# AI Assistant
# ═══════════════════════════════════════════════════════════════════
assistant_router = APIRouter(prefix="/assistant", tags=["AI Assistant"])


@assistant_router.post("/query", response_model=AssistantResponse)
async def ask_assistant(
    body: AssistantQuery,
    user: User = Depends(get_current_user),
):
    """AI research assistant — answers questions about stocks and markets.

    In MVP, returns structured guidance. Full RAG integration will use
    the analysis engines + local LLM for grounded responses.
    """
    query_lower = body.query.lower()

    # Simple intent routing
    if any(word in query_lower for word in ["buy", "sell", "invest", "trade"]):
        return AssistantResponse(
            answer=(
                "ArthNex AI does not give direct buy/sell advice. "
                "Use the Analysis endpoint (/analysis/{symbol}) to get a data-driven "
                "evaluation with composite scores, evidence, and risk warnings. "
                "Every recommendation must be reviewed and approved by you."
            ),
            sources=["ArthNex AI Analysis Engine"],
            confidence="high",
        )

    return AssistantResponse(
        answer=(
            "The AI research assistant is in development. "
            "Currently, you can use:\n"
            "• /analysis/{symbol} — Full stock analysis\n"
            "• /analysis/{symbol}/technical — Technical indicators\n"
            "• /analysis/{symbol}/fundamental — Financial metrics\n"
            "• /market/overview — Market summary\n"
            "• /scanner/run — Stock scanner"
        ),
        sources=["ArthNex AI System"],
        confidence="high",
    )
