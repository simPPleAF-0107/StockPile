"""
StockPile — Stage 1.3 Persistent Backtesting API Router

Authenticated, ownership-enforced FastAPI endpoints backed by PostgreSQL
(`BacktestRun`, `BacktestTrade`, `BacktestEquityPoint`) and the deterministic
chronological Stage 1.3 `BacktestEngine`.
"""
from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.schemas import (
    BacktestCreate,
    BacktestDeleteResponse,
    BacktestEquityCurveListResponse,
    BacktestListResponse,
    BacktestResponse,
    BacktestStatusResponse,
    BacktestTradeListResponse,
)
from backend.app.core.dependencies import get_current_user
from backend.app.database.models.user import User
from backend.app.database.session import get_db
from backend.app.services.backtest_service import (
    BacktestConflictError,
    BacktestModeError,
    BacktestNotFoundError,
    BacktestPersistenceError,
    BacktestService,
    BacktestValidationError,
)

router = APIRouter(prefix="/backtests", tags=["Backtesting"])
backtest_service = BacktestService()


def _translate_service_error(exc: Exception) -> HTTPException:
    if isinstance(exc, BacktestNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, BacktestModeError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, BacktestConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, BacktestValidationError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, BacktestPersistenceError):
        return HTTPException(status_code=500, detail="Internal database error")
    return HTTPException(status_code=500, detail="Internal server error")


@router.post("/", response_model=BacktestResponse, status_code=201)
async def create_backtest(
    body: BacktestCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Execute deterministic chronological backtest against DB data and persist results."""
    try:
        return await backtest_service.create_and_run_backtest(
            db,
            user_id=user.id,
            body=body,
            idempotency_key=idempotency_key,
        )
    except (
        BacktestValidationError,
        BacktestConflictError,
        BacktestModeError,
        BacktestPersistenceError,
    ) as exc:
        raise _translate_service_error(exc) from exc


@router.get("/", response_model=BacktestListResponse)
async def list_backtests(
    strategy_name: str | None = Query(None, min_length=1, max_length=128),
    status: str | None = Query(
        None, pattern="^(PENDING|RUNNING|COMPLETED|FAILED|CANCELLED)$"
    ),
    is_synthetic: bool | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List paginated backtest runs owned by the authenticated user."""
    try:
        return await backtest_service.list_backtests(
            db,
            user_id=user.id,
            strategy_name=strategy_name,
            status=status,
            is_synthetic=is_synthetic,
            limit=limit,
            offset=offset,
        )
    except BacktestPersistenceError as exc:
        raise _translate_service_error(exc) from exc


@router.get("/{backtest_id}", response_model=BacktestResponse)
async def get_backtest(
    backtest_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve full persisted backtest summary, metrics, provenance, and reproducibility."""
    try:
        return await backtest_service.get_backtest(
            db, backtest_id=backtest_id, user_id=user.id
        )
    except (BacktestNotFoundError, BacktestPersistenceError) as exc:
        raise _translate_service_error(exc) from exc


@router.get("/{backtest_id}/trades", response_model=BacktestTradeListResponse)
async def get_backtest_trades(
    backtest_id: UUID,
    symbol: str | None = Query(None, min_length=1, max_length=32),
    exit_reason: str | None = Query(
        None,
        pattern="^(SIGNAL|STOP_LOSS|REBALANCE|FORCED_DELISTING|OPEN_AT_END)$",
    ),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve paginated FIFO trade lot records for an owned backtest run."""
    try:
        return await backtest_service.get_backtest_trades(
            db,
            backtest_id=backtest_id,
            user_id=user.id,
            symbol=symbol,
            exit_reason=exit_reason,
            limit=limit,
            offset=offset,
        )
    except (
        BacktestNotFoundError,
        BacktestValidationError,
        BacktestPersistenceError,
    ) as exc:
        raise _translate_service_error(exc) from exc


@router.get("/{backtest_id}/equity-curve", response_model=BacktestEquityCurveListResponse)
async def get_backtest_equity_curve(
    backtest_id: UUID,
    start_date: date | None = None,
    end_date: date | None = None,
    limit: int = Query(500, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve chronological daily equity points, cash/unsettled balances, and positions."""
    try:
        return await backtest_service.get_backtest_equity_curve(
            db,
            backtest_id=backtest_id,
            user_id=user.id,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
            offset=offset,
        )
    except (
        BacktestNotFoundError,
        BacktestValidationError,
        BacktestPersistenceError,
    ) as exc:
        raise _translate_service_error(exc) from exc


@router.get("/{backtest_id}/status", response_model=BacktestStatusResponse)
async def get_backtest_status(
    backtest_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve execution status, validation report, warnings, failures, and audit logs."""
    try:
        return await backtest_service.get_backtest_status(
            db, backtest_id=backtest_id, user_id=user.id
        )
    except (BacktestNotFoundError, BacktestPersistenceError) as exc:
        raise _translate_service_error(exc) from exc


@router.delete("/{backtest_id}", response_model=BacktestDeleteResponse)
async def delete_backtest(
    backtest_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete an owned backtest run and cascade-remove its trades and equity points."""
    try:
        return await backtest_service.delete_backtest(
            db, backtest_id=backtest_id, user_id=user.id
        )
    except (BacktestNotFoundError, BacktestPersistenceError) as exc:
        raise _translate_service_error(exc) from exc
