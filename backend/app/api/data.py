"""
StockPile — Data Provenance & Ingestion Batches API Router (Stage 1.1)
"""
from __future__ import annotations

from datetime import date

import structlog
from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.schemas import (
    CorporateActionItemResponse,
    CorporateActionListResponse,
    IngestionBatchListResponse,
    IngestionBatchResponse,
)
from backend.app.core.dependencies import get_current_user
from backend.app.data.ingestion.batches import sanitize_batch_metadata
from backend.app.database.models.instrument import Exchange, ExchangeListing, Instrument
from backend.app.database.models.market_data import (
    CorporateAction,
    CorporateActionType,
    IngestionBatch,
)
from backend.app.database.models.user import User
from backend.app.database.session import get_db

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/data", tags=["Data Provenance"])
_SYMBOL_PATH = Path(..., min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._&-]+$")


@router.get("/batches", response_model=IngestionBatchListResponse)
async def list_ingestion_batches(
    dataset_type: str | None = Query(
        None,
        pattern="^(instruments|market_prices|market_indices|index_constituents|corporate_actions|market_cap_history|fundamentals)$",
    ),
    source: str | None = Query(None, min_length=1, max_length=64),
    provenance_tier: str | None = Query(
        None,
        pattern="^(synthetic|local_unverified|official_feed)$",
    ),
    is_synthetic: bool | None = Query(None),
    is_official_feed: bool | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List paginated ingestion batch provenance records without exposing paths or credentials."""
    filters = []
    if dataset_type is not None:
        filters.append(IngestionBatch.dataset_type == dataset_type)
    if source is not None:
        clean_source = source.strip()
        if not clean_source:
            raise HTTPException(status_code=422, detail="source filter must not be blank")
        filters.append(IngestionBatch.source == clean_source)
    if provenance_tier is not None:
        filters.append(IngestionBatch.provenance_tier == provenance_tier)
    if is_synthetic is not None:
        filters.append(IngestionBatch.is_synthetic.is_(is_synthetic))
    if is_official_feed is not None:
        filters.append(IngestionBatch.is_official_feed.is_(is_official_feed))

    count_stmt = select(func.count(IngestionBatch.id))
    rows_stmt = (
        select(IngestionBatch)
        .order_by(IngestionBatch.started_at.desc(), IngestionBatch.id.desc())
        .offset(offset)
        .limit(limit)
    )
    if filters:
        count_stmt = count_stmt.where(*filters)
        rows_stmt = rows_stmt.where(*filters)

    try:
        total = int((await db.execute(count_stmt)).scalar_one() or 0)
        rows = (await db.execute(rows_stmt)).scalars().all()
    except SQLAlchemyError as exc:
        logger.error("Failed to list ingestion batches", error=str(exc))
        raise HTTPException(status_code=500, detail="Internal database error") from exc

    items = [
        IngestionBatchResponse(
            id=row.id,
            dataset_type=row.dataset_type,
            source=row.source,
            provenance_tier=row.provenance_tier,
            is_official_feed=row.is_official_feed,
            is_synthetic=row.is_synthetic,
            checksum_sha256=row.checksum_sha256,
            rows_total=row.rows_total,
            rows_inserted=row.rows_inserted,
            rows_skipped=row.rows_skipped,
            rows_rejected=row.rows_rejected,
            status=row.status,
            started_at=row.started_at,
            completed_at=row.completed_at,
            metadata=sanitize_batch_metadata(row.batch_metadata),
        )
        for row in rows
    ]

    return IngestionBatchListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/corporate-actions/{symbol}", response_model=CorporateActionListResponse)
async def list_corporate_actions(
    symbol: str = _SYMBOL_PATH,
    exchange: str = Query("NSE", pattern="^(NSE|BSE)$"),
    action_type: str | None = Query(
        None,
        pattern="^(SPLIT|BONUS|DIVIDEND|RIGHTS|MERGER|SYMBOL_CHANGE)$",
    ),
    start_date: date | None = None,
    end_date: date | None = None,
    include_synthetic: bool = Query(False),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List DB-persisted corporate actions for a registered instrument with explicit provenance."""
    sym = symbol.upper()
    exch = Exchange(exchange.upper())
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(status_code=422, detail="start_date cannot exceed end_date")

    try:
        inst = (
            await db.execute(
                select(Instrument)
                .join(ExchangeListing, ExchangeListing.instrument_id == Instrument.id)
                .where(ExchangeListing.symbol == sym, ExchangeListing.exchange == exch)
            )
        ).scalar_one_or_none()
        if inst is None:
            raise HTTPException(
                status_code=404,
                detail=f"Instrument {sym} ({exch.value}) is not registered in DB; external fallback disabled",
            )

        filters = [CorporateAction.instrument_id == inst.id]
        if not include_synthetic:
            filters.append(CorporateAction.is_synthetic.is_(False))
        if action_type is not None:
            filters.append(CorporateAction.action_type == CorporateActionType(action_type))
        if start_date is not None:
            filters.append(CorporateAction.ex_date >= start_date)
        if end_date is not None:
            filters.append(CorporateAction.ex_date <= end_date)

        total = int((await db.execute(select(func.count(CorporateAction.id)).where(*filters))).scalar_one() or 0)
        rows = (
            await db.execute(
                select(CorporateAction)
                .where(*filters)
                .order_by(CorporateAction.ex_date.asc(), CorporateAction.action_type.asc())
                .offset(offset)
                .limit(limit)
            )
        ).scalars().all()
    except SQLAlchemyError as exc:
        logger.error("Failed to query corporate actions", symbol=sym, error=str(exc))
        raise HTTPException(status_code=500, detail="Internal database error") from exc

    warnings: list[str] = []
    if any(r.is_synthetic for r in rows):
        warnings.append(
            "SYNTHETIC_DATA: Response includes synthetic corporate action fixtures (is_synthetic=True)"
        )
    if any(not r.is_official_feed and not r.is_synthetic for r in rows):
        warnings.append(
            "LOCAL_UNVERIFIED: Corporate actions from local CSV require official exchange verification"
        )

    items = [
        CorporateActionItemResponse(
            id=r.id,
            instrument_id=r.instrument_id,
            action_type=r.action_type.value
            if isinstance(r.action_type, CorporateActionType)
            else str(r.action_type),
            ex_date=r.ex_date,
            record_date=r.record_date,
            ratio_numerator=float(r.ratio_numerator) if r.ratio_numerator is not None else None,
            ratio_denominator=float(r.ratio_denominator) if r.ratio_denominator is not None else None,
            cash_amount=float(r.cash_amount) if r.cash_amount is not None else None,
            notes=r.notes,
            source=r.source,
            provenance_tier=r.provenance_tier,
            is_official_feed=r.is_official_feed,
            is_synthetic=r.is_synthetic,
            retrieved_at=r.retrieved_at,
        )
        for r in rows
    ]
    return CorporateActionListResponse(
        symbol=sym,
        exchange=exch.value,
        instrument_id=inst.id,
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        warnings=warnings,
    )
