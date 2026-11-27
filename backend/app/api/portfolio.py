"""
ArthNex AI — Portfolio API Router
"""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.schemas import (
    HoldingResponse, PortfolioCreate, PortfolioResponse,
)
from backend.app.core.dependencies import get_current_user
from backend.app.database.session import get_db
from backend.app.database.models.portfolio import Portfolio, Holding
from backend.app.database.models.user import User

router = APIRouter(prefix="/portfolios", tags=["Portfolio"])


@router.get("/", response_model=list[PortfolioResponse])
async def list_portfolios(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Portfolio).where(Portfolio.user_id == user.id)
    )
    return result.scalars().all()


@router.post("/", response_model=PortfolioResponse, status_code=201)
async def create_portfolio(
    body: PortfolioCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    portfolio = Portfolio(
        user_id=user.id,
        name=body.name,
        initial_capital=body.initial_capital,
        cash_balance=body.initial_capital,
        trading_mode="PAPER",
    )
    db.add(portfolio)
    await db.flush()
    return portfolio


@router.get("/{portfolio_id}", response_model=PortfolioResponse)
async def get_portfolio(
    portfolio_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Portfolio).where(
            Portfolio.id == portfolio_id, Portfolio.user_id == user.id
        )
    )
    portfolio = result.scalar_one_or_none()
    if not portfolio:
        raise HTTPException(404, "Portfolio not found")
    return portfolio


@router.get("/{portfolio_id}/holdings", response_model=list[HoldingResponse])
async def get_holdings(
    portfolio_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Verify ownership
    result = await db.execute(
        select(Portfolio).where(
            Portfolio.id == portfolio_id, Portfolio.user_id == user.id
        )
    )
    if not result.scalar_one_or_none():
        raise HTTPException(404, "Portfolio not found")

    result = await db.execute(
        select(Holding).where(Holding.portfolio_id == portfolio_id)
    )
    holdings = result.scalars().all()
    return [
        HoldingResponse(
            instrument_id=h.instrument_id,
            quantity=h.quantity,
            average_price=float(h.average_price),
            current_value=float(h.current_value) if h.current_value else None,
            unrealized_pnl=float(h.unrealized_pnl) if h.unrealized_pnl else None,
        )
        for h in holdings
    ]
