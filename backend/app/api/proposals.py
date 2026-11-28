"""
StockPile — Trade Proposals API Router (Stage 0.5)

Manages paper trade proposal lifecycle with `Idempotency-Key` support, live DB
risk revalidation at approval, and transactional `PaperOrder`/`Trade`/`Holding`
ledger execution via `PaperTradingService`.
"""
from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.schemas import (
    ProposalApprovalResponse,
    ProposalCreate,
    ProposalResponse,
    RejectRequest,
)
from backend.app.core.dependencies import get_current_user
from backend.app.database.models.instrument import ExchangeListing
from backend.app.database.models.portfolio import Portfolio
from backend.app.database.models.trading import ProposalStatus, Side, TradeProposal
from backend.app.database.models.user import User
from backend.app.database.session import get_db
from backend.app.services.paper_trading_service import (
    PaperTradingPersistenceError,
    PaperTradingService,
)

router = APIRouter(prefix="/proposals", tags=["Trade Proposals"])
paper_trading_service = PaperTradingService()


def _serialize_proposal(p: TradeProposal, symbol: str | None) -> ProposalResponse:
    side_str = p.side.value if isinstance(p.side, Side) else str(p.side)
    status_str = p.status.value if isinstance(p.status, ProposalStatus) else str(p.status)
    return ProposalResponse(
        id=p.id,
        portfolio_id=p.portfolio_id,
        instrument_id=p.instrument_id,
        symbol=symbol,
        side=side_str,
        quantity=p.quantity,
        entry_price=float(p.entry_price),
        stop_loss=float(p.stop_loss) if p.stop_loss is not None else None,
        target_price=float(p.target_price) if p.target_price is not None else None,
        composite_score=float(p.composite_score) if p.composite_score is not None else None,
        rationale=p.rationale,
        idempotency_key=p.idempotency_key,
        status=status_str,
        expires_at=p.expires_at,
        created_at=p.created_at,
    )


@router.get("/", response_model=list[ProposalResponse])
async def list_proposals(
    portfolio_id: UUID | None = None,
    status: str | None = Query(None, pattern="^(PENDING|APPROVED|REJECTED|EXPIRED|EXECUTED)$"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    query = select(TradeProposal).join(Portfolio).where(Portfolio.user_id == user.id)
    if portfolio_id:
        query = query.where(TradeProposal.portfolio_id == portfolio_id)
    if status:
        query = query.where(TradeProposal.status == ProposalStatus(status))
    query = query.order_by(TradeProposal.created_at.desc()).limit(100)

    proposals = (await db.execute(query)).scalars().all()
    if not proposals:
        return []

    inst_ids = {p.instrument_id for p in proposals}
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

    return [_serialize_proposal(p, sym_map.get(p.instrument_id)) for p in proposals]


@router.post("/", response_model=ProposalResponse, status_code=201)
async def create_proposal(
    body: ProposalCreate,
    portfolio_id: UUID = Query(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        outcome = await paper_trading_service.create_proposal(
            db,
            portfolio_id=portfolio_id,
            user_id=user.id,
            instrument_id=body.instrument_id,
            side=body.side,
            quantity=body.quantity,
            entry_price=body.entry_price,
            stop_loss=body.stop_loss,
            target_price=body.target_price,
            strategy_name=body.strategy_name,
            idempotency_key=idempotency_key,
        )
    except PaperTradingPersistenceError as exc:
        raise HTTPException(status_code=500, detail="Internal database error") from exc

    if not outcome.ok or outcome.proposal is None:
        raise HTTPException(status_code=outcome.http_status, detail=outcome.detail or "Proposal rejected")

    return _serialize_proposal(outcome.proposal, outcome.symbol)


@router.post("/{proposal_id}/approve", response_model=ProposalApprovalResponse)
async def approve_proposal(
    proposal_id: UUID,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Revalidate risk/market data, execute simulated fill, and persist ledger atomically."""
    try:
        outcome = await paper_trading_service.approve_and_execute_proposal(
            db,
            proposal_id=proposal_id,
            user_id=user.id,
            idempotency_key=idempotency_key,
        )
    except PaperTradingPersistenceError as exc:
        raise HTTPException(status_code=500, detail="Internal database error") from exc

    if not outcome.ok or outcome.payload is None:
        detail: Any = (
            {"message": outcome.detail, "rejections": outcome.rejections}
            if outcome.rejections
            else (outcome.detail or "Proposal execution rejected")
        )
        raise HTTPException(status_code=outcome.http_status, detail=detail)

    return outcome.payload


@router.post("/{proposal_id}/reject")
async def reject_proposal(
    proposal_id: UUID,
    body: RejectRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        outcome = await paper_trading_service.reject_proposal(
            db,
            proposal_id=proposal_id,
            user_id=user.id,
            reason=body.reason,
        )
    except PaperTradingPersistenceError as exc:
        raise HTTPException(status_code=500, detail="Internal database error") from exc

    if not outcome.ok:
        raise HTTPException(status_code=outcome.http_status, detail=outcome.detail or "Rejection failed")

    return {"status": "REJECTED", "proposal_id": str(proposal_id), "reason": body.reason}
