"""
StockPile — Stock Analysis API Router (Stage 0.4)

Integrates Stage 0.3 engines under the canonical ADR-008 `AnalysisResult`
contract with DB-first loading, explicit provider fallback, and atomic
persistence/retrieval via `stock_analyses`.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.schemas import (
    AnalysisResponse,
    FundamentalAnalysisResponse,
    TechnicalAnalysisResponse,
)
from backend.app.core.dependencies import get_current_user
from backend.app.database.models.user import User
from backend.app.database.session import get_db
from backend.app.services.analysis_service import (
    AnalysisService,
    DataNotFoundError,
    PersistenceError,
    ProviderFetchError,
    bundle_to_response_dict,
)

router = APIRouter(prefix="/analysis", tags=["Analysis"])
analysis_service = AnalysisService()
_SYMBOL_PATH = Path(..., min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._&-]+$")


@router.get("/{symbol}", response_model=AnalysisResponse)
async def full_analysis(
    symbol: str = _SYMBOL_PATH,
    exchange: str = Query("NSE", pattern="^(NSE|BSE)$"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Run full stock analysis across all Stage 0.3 engines and persist if registered."""
    try:
        bundle = await analysis_service.analyze_and_persist(
            db,
            symbol=symbol,
            exchange=exchange,
        )
    except ProviderFetchError as exc:
        raise HTTPException(
            status_code=502,
            detail="Upstream market data provider unavailable",
        ) from exc
    except DataNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PersistenceError as exc:
        raise HTTPException(status_code=500, detail="Internal database error") from exc

    return bundle_to_response_dict(bundle)


@router.get("/{symbol}/latest", response_model=AnalysisResponse)
async def latest_persisted_analysis(
    symbol: str = _SYMBOL_PATH,
    exchange: str = Query("NSE", pattern="^(NSE|BSE)$"),
    analysis_date: date | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve the latest persisted canonical analysis from `stock_analyses`."""
    try:
        bundle = await analysis_service.get_persisted_analysis(
            db,
            symbol=symbol,
            exchange=exchange,
            analysis_date=analysis_date,
        )
    except PersistenceError as exc:
        raise HTTPException(status_code=500, detail="Internal database error") from exc

    if bundle is None:
        raise HTTPException(
            status_code=404,
            detail=f"No persisted analysis found for {symbol.upper()} ({exchange.upper()})",
        )
    return bundle_to_response_dict(bundle)


@router.get("/{symbol}/technical", response_model=TechnicalAnalysisResponse)
async def technical_analysis(
    symbol: str = _SYMBOL_PATH,
    exchange: str = Query("NSE", pattern="^(NSE|BSE)$"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Detailed technical analysis using Stage 0.3 `TechnicalAnalyzer` and canonical contract."""
    try:
        return await analysis_service.get_technical_only(db, symbol=symbol, exchange=exchange)
    except ProviderFetchError as exc:
        raise HTTPException(
            status_code=502,
            detail="Upstream market data provider unavailable",
        ) from exc
    except DataNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PersistenceError as exc:
        raise HTTPException(status_code=500, detail="Internal database error") from exc


@router.get("/{symbol}/fundamental", response_model=FundamentalAnalysisResponse)
async def fundamental_analysis(
    symbol: str = _SYMBOL_PATH,
    exchange: str = Query("NSE", pattern="^(NSE|BSE)$"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Detailed fundamental analysis using Stage 0.3 `FundamentalAnalyzer` and canonical contract."""
    try:
        return await analysis_service.get_fundamental_only(db, symbol=symbol, exchange=exchange)
    except ProviderFetchError as exc:
        raise HTTPException(
            status_code=502,
            detail="Upstream market data provider unavailable",
        ) from exc
    except DataNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PersistenceError as exc:
        raise HTTPException(status_code=500, detail="Internal database error") from exc
