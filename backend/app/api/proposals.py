"""
ArthNex AI — Trade Proposals API Router
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.schemas import ProposalCreate, ProposalResponse, RejectRequest
from backend.app.core.dependencies import get_current_user
from backend.app.database.session import get_db
from backend.app.database.models.portfolio import Portfolio
from backend.app.database.models.trading import TradeProposal, ProposalStatus
from backend.app.database.models.audit import AuditLog
from backend.app.database.models.user import User

router = APIRouter(prefix="/proposals", tags=["Trade Proposals"])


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
        query = query.where(TradeProposal.status == status)
    query = query.order_by(TradeProposal.created_at.desc()).limit(100)

    result = await db.execute(query)
    return result.scalars().all()


@router.post("/", response_model=ProposalResponse, status_code=201)
async def create_proposal(
    body: ProposalCreate,
    portfolio_id: UUID = Query(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Verify portfolio ownership
    result = await db.execute(
        select(Portfolio).where(Portfolio.id == portfolio_id, Portfolio.user_id == user.id)
    )
    portfolio = result.scalar_one_or_none()
    if not portfolio:
        raise HTTPException(404, "Portfolio not found")

    proposal = TradeProposal(
        portfolio_id=portfolio_id,
        instrument_id=body.instrument_id,
        strategy_name=body.strategy_name,
        side=body.side,
        quantity=body.quantity,
        entry_price=body.entry_price,
        stop_loss=body.stop_loss,
        target_price=body.target_price,
        rationale={"source": "manual", "user_created": True},
        status=ProposalStatus.PENDING,
        expires_at=datetime.now(timezone.utc) + timedelta(days=2),
    )
    db.add(proposal)

    # Audit log
    db.add(AuditLog(
        user_id=user.id,
        action="PROPOSAL_CREATED",
        entity_type="TradeProposal",
        entity_id=str(proposal.id),
        new_value={"side": body.side, "quantity": body.quantity, "price": body.entry_price},
    ))

    await db.flush()
    return proposal


@router.post("/{proposal_id}/approve")
async def approve_proposal(
    proposal_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(TradeProposal)
        .join(Portfolio)
        .where(TradeProposal.id == proposal_id, Portfolio.user_id == user.id)
    )
    proposal = result.scalar_one_or_none()
    if not proposal:
        raise HTTPException(404, "Proposal not found")

    if proposal.status != ProposalStatus.PENDING.value:
        raise HTTPException(400, f"Proposal is {proposal.status}, not PENDING")

    if proposal.expires_at and proposal.expires_at < datetime.now(timezone.utc):
        proposal.status = ProposalStatus.EXPIRED
        raise HTTPException(400, "Proposal has expired")

    # TODO: Re-validate price, risk, and cash before approval
    proposal.status = ProposalStatus.APPROVED

    db.add(AuditLog(
        user_id=user.id,
        action="PROPOSAL_APPROVED",
        entity_type="TradeProposal",
        entity_id=str(proposal.id),
    ))

    return {"status": "APPROVED", "proposal_id": str(proposal_id)}


@router.post("/{proposal_id}/reject")
async def reject_proposal(
    proposal_id: UUID,
    body: RejectRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(TradeProposal)
        .join(Portfolio)
        .where(TradeProposal.id == proposal_id, Portfolio.user_id == user.id)
    )
    proposal = result.scalar_one_or_none()
    if not proposal:
        raise HTTPException(404, "Proposal not found")

    proposal.status = ProposalStatus.REJECTED

    db.add(AuditLog(
        user_id=user.id,
        action="PROPOSAL_REJECTED",
        entity_type="TradeProposal",
        entity_id=str(proposal.id),
        new_value={"reason": body.reason},
    ))

    return {"status": "REJECTED", "reason": body.reason}
