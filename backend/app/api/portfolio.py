"""
StockPile — Portfolio, Holdings & Order/Trade History API Router (Stage 0.5)
"""
from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.schemas import (
    HoldingResponse,
    PaperOrderResponse,
    PortfolioCreate,
    PortfolioResponse,
    TradeResponse,
)
from backend.app.config import settings
from backend.app.core.dependencies import get_current_user
from backend.app.database.models.audit import AuditLog
from backend.app.database.models.instrument import ExchangeListing, Instrument
from backend.app.database.models.market_data import MarketPrice
from backend.app.database.models.portfolio import Holding, Portfolio, TradingMode
from backend.app.database.models.trading import OrderStatus, PaperOrder, Side, Trade
from backend.app.database.models.user import User
from backend.app.database.session import get_db
from backend.app.portfolio.manager import CASH_QUANT, PRICE_QUANT, quantize_decimal

router = APIRouter(prefix="/portfolios", tags=["Portfolio"])


async def _load_latest_db_prices(db: AsyncSession, instrument_ids: set[int]) -> dict[int, Decimal]:
    if not instrument_ids:
        return {}
    prices: dict[int, Decimal] = {}
    for iid in instrument_ids:
        px = (
            await db.execute(
                select(MarketPrice.close)
                .where(MarketPrice.instrument_id == iid)
                .order_by(desc(MarketPrice.trading_date))
                .limit(1)
            )
        ).scalar_one_or_none()
        if px is not None:
            prices[iid] = quantize_decimal(px, PRICE_QUANT)
    return prices


async def _serialize_portfolios(
    db: AsyncSession, portfolios: list[Portfolio]
) -> list[PortfolioResponse]:
    if not portfolios:
        return []
    port_ids = [p.id for p in portfolios]
    holding_rows = (
        await db.execute(select(Holding).where(Holding.portfolio_id.in_(port_ids)))
    ).scalars().all()
    inst_ids = {h.instrument_id for h in holding_rows}
    latest_prices = await _load_latest_db_prices(db, inst_ids)

    by_port: dict[UUID, list[Holding]] = {}
    for h in holding_rows:
        by_port.setdefault(h.portfolio_id, []).append(h)

    responses: list[PortfolioResponse] = []
    for p in portfolios:
        cash = quantize_decimal(p.cash_balance, CASH_QUANT)
        init_cap = quantize_decimal(p.initial_capital, CASH_QUANT)
        rpnl = quantize_decimal(p.realized_pnl, CASH_QUANT)
        invested = Decimal("0.00")
        for h in by_port.get(p.id, []):
            mark_px = latest_prices.get(h.instrument_id)
            if mark_px is not None:
                invested += quantize_decimal(mark_px * Decimal(h.quantity), CASH_QUANT)
            else:
                invested += quantize_decimal(h.cost_basis, CASH_QUANT)
        total_val = quantize_decimal(cash + invested, CASH_QUANT)
        ret_pct = (
            float(((total_val - init_cap) / init_cap * Decimal("100")).quantize(Decimal("0.01")))
            if init_cap > 0
            else 0.0
        )
        mode_str = p.trading_mode.value if isinstance(p.trading_mode, TradingMode) else str(p.trading_mode)
        responses.append(
            PortfolioResponse(
                id=p.id,
                name=p.name,
                initial_capital=float(init_cap),
                cash_balance=float(cash),
                realized_pnl=float(rpnl),
                trading_mode=mode_str,
                created_at=p.created_at,
                total_value=float(total_val),
                total_return_pct=ret_pct,
            )
        )
    return responses


@router.get("/", response_model=list[PortfolioResponse])
async def list_portfolios(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    port_res = await db.execute(select(Portfolio).where(Portfolio.user_id == user.id))
    portfolios = list(port_res.scalars().all())
    return await _serialize_portfolios(db, portfolios)


@router.post("/", response_model=PortfolioResponse, status_code=201)
async def create_portfolio(
    body: PortfolioCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if settings.trading_mode.value != TradingMode.PAPER.value:
        raise HTTPException(403, "Only PAPER trading mode is allowed")

    cap = quantize_decimal(body.initial_capital, CASH_QUANT)
    portfolio = Portfolio(
        user_id=user.id,
        name=body.name.strip(),
        initial_capital=cap,
        cash_balance=cap,
        realized_pnl=Decimal("0.00"),
        trading_mode=TradingMode.PAPER,
    )
    db.add(portfolio)
    await db.flush()

    db.add(
        AuditLog(
            user_id=user.id,
            action="PORTFOLIO_CREATED",
            entity_type="Portfolio",
            entity_id=str(portfolio.id),
            new_value={
                "name": portfolio.name,
                "initial_capital": str(cap),
                "trading_mode": TradingMode.PAPER.value,
            },
        )
    )
    await db.flush()
    return (await _serialize_portfolios(db, [portfolio]))[0]


@router.get("/{portfolio_id}", response_model=PortfolioResponse)
async def get_portfolio(
    portfolio_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    port_res = await db.execute(
        select(Portfolio).where(Portfolio.id == portfolio_id, Portfolio.user_id == user.id)
    )
    portfolio = port_res.scalar_one_or_none()
    if portfolio is None:
        raise HTTPException(404, "Portfolio not found")
    return (await _serialize_portfolios(db, [portfolio]))[0]


@router.get("/{portfolio_id}/holdings", response_model=list[HoldingResponse])
async def get_holdings(
    portfolio_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    port_res = await db.execute(
        select(Portfolio).where(Portfolio.id == portfolio_id, Portfolio.user_id == user.id)
    )
    portfolio = port_res.scalar_one_or_none()
    if portfolio is None:
        raise HTTPException(404, "Portfolio not found")

    holding_res = await db.execute(
        select(Holding).where(Holding.portfolio_id == portfolio_id).order_by(Holding.id.asc())
    )
    holdings = list(holding_res.scalars().all())
    if not holdings:
        return []

    inst_ids = {h.instrument_id for h in holdings}
    inst_rows = (
        await db.execute(select(Instrument).where(Instrument.id.in_(inst_ids)))
    ).scalars().all()
    inst_map = {i.id: i for i in inst_rows}

    listing_rows = (
        await db.execute(
            select(ExchangeListing.instrument_id, ExchangeListing.symbol)
            .where(ExchangeListing.instrument_id.in_(inst_ids))
            .order_by(ExchangeListing.exchange.asc())
        )
    ).all()
    sym_map: dict[int, str] = {}
    for iid, sym in listing_rows:
        sym_map.setdefault(iid, sym)

    latest_prices = await _load_latest_db_prices(db, inst_ids)

    cash = quantize_decimal(portfolio.cash_balance, CASH_QUANT)
    invested = Decimal("0.00")
    for h in holdings:
        cur_px = latest_prices.get(h.instrument_id)
        val = (
            quantize_decimal(cur_px * Decimal(h.quantity), CASH_QUANT)
            if cur_px is not None
            else quantize_decimal(h.cost_basis, CASH_QUANT)
        )
        invested += val
    total_equity = quantize_decimal(cash + invested, CASH_QUANT)

    out: list[HoldingResponse] = []
    for h in holdings:
        cur_px = latest_prices.get(h.instrument_id)
        basis = quantize_decimal(h.cost_basis, CASH_QUANT)
        cur_val = quantize_decimal(cur_px * Decimal(h.quantity), CASH_QUANT) if cur_px is not None else None
        upnl = quantize_decimal(cur_val - basis, CASH_QUANT) if cur_val is not None else None
        upnl_pct = (
            round(float(upnl / basis * Decimal("100")), 2)
            if upnl is not None and basis > 0
            else None
        )
        alloc_pct = (
            round(float(cur_val / total_equity * Decimal("100")), 2)
            if cur_val is not None and total_equity > 0
            else None
        )
        inst = inst_map.get(h.instrument_id)
        out.append(
            HoldingResponse(
                instrument_id=h.instrument_id,
                symbol=sym_map.get(h.instrument_id),
                company_name=inst.company_name if inst is not None else None,
                quantity=h.quantity,
                average_price=float(h.average_price),
                cost_basis=float(basis),
                current_price=float(cur_px) if cur_px is not None else None,
                current_value=float(cur_val) if cur_val is not None else None,
                unrealized_pnl=float(upnl) if upnl is not None else None,
                unrealized_pnl_pct=upnl_pct,
                allocation_pct=alloc_pct,
            )
        )
    return out


@router.get("/{portfolio_id}/orders", response_model=list[PaperOrderResponse])
async def get_portfolio_orders(
    portfolio_id: UUID,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    port_res = await db.execute(
        select(Portfolio.id).where(Portfolio.id == portfolio_id, Portfolio.user_id == user.id)
    )
    if port_res.scalar_one_or_none() is None:
        raise HTTPException(404, "Portfolio not found")

    order_rows = (
        await db.execute(
            select(PaperOrder)
            .where(PaperOrder.portfolio_id == portfolio_id)
            .order_by(desc(PaperOrder.created_at), desc(PaperOrder.id))
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()
    return [
        PaperOrderResponse(
            id=o.id,
            portfolio_id=o.portfolio_id,
            proposal_id=o.proposal_id,
            side=o.side.value if isinstance(o.side, Side) else str(o.side),
            quantity=o.quantity,
            order_price=float(o.order_price),
            fill_price=float(o.fill_price) if o.fill_price is not None else None,
            fill_quantity=o.fill_quantity,
            status=o.status.value if isinstance(o.status, OrderStatus) else str(o.status),
            charges=(
                {k: float(v) for k, v in o.charges.items()}
                if isinstance(o.charges, dict)
                else None
            ),
            idempotency_key=o.idempotency_key,
            created_at=o.created_at,
            filled_at=o.filled_at,
        )
        for o in order_rows
    ]


@router.get("/{portfolio_id}/trades", response_model=list[TradeResponse])
async def get_portfolio_trades(
    portfolio_id: UUID,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    port_res = await db.execute(
        select(Portfolio.id).where(Portfolio.id == portfolio_id, Portfolio.user_id == user.id)
    )
    if port_res.scalar_one_or_none() is None:
        raise HTTPException(404, "Portfolio not found")

    trade_rows = (
        await db.execute(
            select(Trade)
            .join(PaperOrder, PaperOrder.id == Trade.order_id)
            .where(PaperOrder.portfolio_id == portfolio_id)
            .order_by(desc(Trade.created_at), desc(Trade.id))
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()
    return [
        TradeResponse(
            id=t.id,
            order_id=t.order_id,
            quantity=t.quantity,
            fill_price=float(t.fill_price),
            brokerage=float(t.brokerage),
            stt=float(t.stt),
            exchange_charges=float(t.exchange_charges),
            sebi_fee=float(t.sebi_fee),
            gst=float(t.gst),
            stamp_duty=float(t.stamp_duty),
            total_charges=float(t.total_charges),
            net_amount=float(t.net_amount),
            realized_pnl=float(t.realized_pnl) if t.realized_pnl is not None else None,
            created_at=t.created_at,
        )
        for t in trade_rows
    ]
