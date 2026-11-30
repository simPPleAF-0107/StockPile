"""
StockPile — Scanner, Risk, Watchlist, Backtest, Assistant API Routers (Stage 0.5)
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

import pandas as pd
import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.schemas import (
    AssistantQuery,
    AssistantResponse,
    InstrumentSummary,
    RiskReport,
    ScannerRequest,
    ScannerResult,
    ScoreBreakdown,
    StressTestRequest,
    WatchlistAddItem,
    WatchlistCreate,
)
from backend.app.core.dependencies import get_current_user
from backend.app.database.models.analysis import Decision, StockAnalysis
from backend.app.database.models.instrument import (
    Exchange,
    ExchangeListing,
    Instrument,
    MarketCapCategory,
)
from backend.app.database.models.market_data import DailyReturn, MarketIndex, MarketPrice
from backend.app.database.models.portfolio import Holding, Portfolio
from backend.app.database.models.user import User
from backend.app.database.models.watchlist import Watchlist, WatchlistItem
from backend.app.database.session import get_db
from backend.app.engines.risk.engine import PortfolioRiskReport, RiskEngine
from backend.app.portfolio.manager import CASH_QUANT, PRICE_QUANT, quantize_decimal

logger = structlog.get_logger(__name__)

_ALLOWED_SORT_FIELDS = {
    "composite_score",
    "fundamental_score",
    "technical_score",
    "sentiment_score",
    "quality_score",
    "rsi",
    "relative_volume",
}


# ═══════════════════════════════════════════════════════════════════
# Scanner (DB-backed — zero external provider calls)
# ═══════════════════════════════════════════════════════════════════
scanner_router = APIRouter(prefix="/scanner", tags=["Scanner"])


def _volume_matches(rel_vol: float | None, mode: str) -> bool:
    if rel_vol is None:
        return False
    norm = mode.strip().upper()
    if norm == "HIGH":
        return rel_vol >= 1.5
    if norm == "ELEVATED":
        return rel_vol >= 1.2
    if norm == "NORMAL":
        return 0.5 <= rel_vol < 1.5
    if norm == "LOW":
        return rel_vol < 0.5
    return True


@scanner_router.post("/run")
async def run_scanner(
    body: ScannerRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Run DB-backed stock screener over latest persisted `stock_analyses`."""
    if body.sort_by not in _ALLOWED_SORT_FIELDS:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported sort_by={body.sort_by!r}; allowed: {sorted(_ALLOWED_SORT_FIELDS)}",
        )
    if body.exchange is not None and body.exchange.upper() not in {"NSE", "BSE"}:
        raise HTTPException(status_code=422, detail="exchange must be NSE or BSE")

    try:
        analysis_rows = (
            await db.execute(
                select(StockAnalysis).order_by(
                    StockAnalysis.instrument_id.asc(),
                    StockAnalysis.analysis_date.desc(),
                )
            )
        ).scalars().all()
        latest_by_inst: dict[int, StockAnalysis] = {}
        for row in analysis_rows:
            if row.instrument_id not in latest_by_inst:
                latest_by_inst[row.instrument_id] = row

        if not latest_by_inst:
            return {
                "status": "scanner_executed",
                "source": "postgresql",
                "total": 0,
                "filters_applied": body.model_dump(exclude_unset=True),
                "results": [],
                "note": "No persisted analyses found in stock_analyses.",
            }

        inst_ids = set(latest_by_inst.keys())
        inst_rows = (
            await db.execute(
                select(Instrument).where(Instrument.id.in_(inst_ids), Instrument.active.is_(True))
            )
        ).scalars().all()
        inst_map = {i.id: i for i in inst_rows}

        listing_stmt = select(ExchangeListing).where(ExchangeListing.instrument_id.in_(inst_ids))
        if body.exchange:
            listing_stmt = listing_stmt.where(
                ExchangeListing.exchange == Exchange(body.exchange.upper())
            )
        listing_rows = (
            await db.execute(listing_stmt.order_by(ExchangeListing.exchange.asc()))
        ).scalars().all()
        sym_map: dict[int, str] = {}
        exch_map: dict[int, str] = {}
        for lst in listing_rows:
            sym_map.setdefault(lst.instrument_id, lst.symbol)
            exch_str = lst.exchange.value if isinstance(lst.exchange, Exchange) else str(lst.exchange)
            exch_map.setdefault(lst.instrument_id, exch_str)
    except SQLAlchemyError as exc:
        logger.error("Scanner DB query failed", error=str(exc))
        raise HTTPException(status_code=500, detail="Internal database error") from exc

    sector_filter = {s.strip().lower() for s in body.sectors if s.strip()}
    mcap_filter = body.market_cap.strip().upper() if body.market_cap else None
    trend_filter = body.trend.strip().upper() if body.trend else None

    candidates: list[tuple[float, ScannerResult]] = []
    for iid, analysis in latest_by_inst.items():
        inst = inst_map.get(iid)
        if inst is None:
            continue
        if body.exchange is not None and iid not in sym_map:
            continue
        if sector_filter and (inst.sector or "").strip().lower() not in sector_filter:
            continue
        mcap_str = (
            inst.market_cap_category.value
            if isinstance(inst.market_cap_category, MarketCapCategory)
            else (str(inst.market_cap_category) if inst.market_cap_category is not None else None)
        )
        if mcap_filter and (mcap_str or "").upper() != mcap_filter:
            continue

        comp = analysis.composite_score
        fund = analysis.fundamental_score
        tech = analysis.technical_score
        if body.min_composite_score > 0 and (comp is None or comp < body.min_composite_score):
            continue
        if body.min_fundamental_score > 0 and (fund is None or fund < body.min_fundamental_score):
            continue
        if body.min_technical_score > 0 and (tech is None or tech < body.min_technical_score):
            continue

        ev_blob = analysis.evidence or {}
        dq_blob = analysis.data_quality or {}
        tech_ind = ev_blob.get("technical_indicators") or {}
        rsi_val = tech_ind.get("rsi_14")
        rel_vol_val = tech_ind.get("relative_volume_20d")
        trend_val = ev_blob.get("trend")

        if body.rsi_min is not None and (rsi_val is None or float(rsi_val) < body.rsi_min):
            continue
        if body.rsi_max is not None and (rsi_val is None or float(rsi_val) > body.rsi_max):
            continue
        if trend_filter and (trend_val or "").upper() != trend_filter:
            continue
        if body.volume_filter and not _volume_matches(
            float(rel_vol_val) if rel_vol_val is not None else None, body.volume_filter
        ):
            continue

        dec_str = (
            analysis.decision.value
            if isinstance(analysis.decision, Decision)
            else (str(analysis.decision) if analysis.decision is not None else "INSUFFICIENT_EVIDENCE")
        )
        sort_lookup = {
            "composite_score": comp,
            "fundamental_score": fund,
            "technical_score": tech,
            "sentiment_score": analysis.sentiment_score,
            "quality_score": analysis.quality_score,
            "rsi": float(rsi_val) if rsi_val is not None else None,
            "relative_volume": float(rel_vol_val) if rel_vol_val is not None else None,
        }
        raw_key = sort_lookup[body.sort_by]
        sort_val = float(raw_key) if raw_key is not None else float("-inf")

        item = ScannerResult(
            instrument=InstrumentSummary(
                id=inst.id,
                isin=inst.isin,
                company_name=inst.company_name,
                sector=inst.sector,
                industry=inst.industry,
                market_cap_category=mcap_str,
            ),
            symbol=sym_map.get(inst.id),
            exchange=exch_map.get(inst.id),
            scores=ScoreBreakdown(
                fundamental_score=fund,
                technical_score=tech,
                ml_score=analysis.ml_score,
                sentiment_score=analysis.sentiment_score,
                quality_score=analysis.quality_score,
                composite_score=comp,
            ),
            decision=dec_str,
            trend=trend_val,
            rsi=round(float(rsi_val), 2) if rsi_val is not None else None,
            relative_volume=round(float(rel_vol_val), 2) if rel_vol_val is not None else None,
            analysis_date=analysis.analysis_date,
            data_coverage=float(dq_blob.get("data_coverage", 0.0) or 0.0),
            insufficient_evidence=bool(dq_blob.get("insufficient_evidence", False)),
        )
        candidates.append((sort_val, item))

    candidates.sort(key=lambda pair: (pair[0], pair[1].instrument.id), reverse=True)
    total = len(candidates)
    sliced = [item.model_dump() for _, item in candidates[body.offset : body.offset + body.limit]]
    return {
        "status": "scanner_executed",
        "source": "postgresql",
        "total": total,
        "filters_applied": body.model_dump(exclude_unset=True),
        "results": sliced,
    }


# ═══════════════════════════════════════════════════════════════════
# Risk (DB-backed via Stage 0.3 RiskEngine)
# ═══════════════════════════════════════════════════════════════════
risk_router = APIRouter(prefix="/risk", tags=["Risk"])


async def _build_portfolio_risk_report(
    db: AsyncSession, portfolio: Portfolio
) -> PortfolioRiskReport:
    holdings = (
        await db.execute(
            select(Holding).where(Holding.portfolio_id == portfolio.id).order_by(Holding.id.asc())
        )
    ).scalars().all()
    cash_float = float(quantize_decimal(portfolio.cash_balance, CASH_QUANT))

    risk_engine = RiskEngine()
    if not holdings:
        return risk_engine.compute_portfolio_risk([], cash_balance=cash_float)

    inst_ids = [h.instrument_id for h in holdings]
    inst_rows = (
        await db.execute(select(Instrument).where(Instrument.id.in_(inst_ids)))
    ).scalars().all()
    inst_map = {i.id: i for i in inst_rows}

    holdings_payload: list[dict[str, Any]] = []
    returns_dict: dict[int, pd.Series] = {}
    extra_warnings: list[str] = []

    for h in holdings:
        price_rows = (
            await db.execute(
                select(MarketPrice)
                .where(MarketPrice.instrument_id == h.instrument_id)
                .order_by(MarketPrice.trading_date.asc())
            )
        ).scalars().all()

        if price_rows:
            cur_px = float(quantize_decimal(price_rows[-1].close, PRICE_QUANT))
        else:
            cur_px = float(quantize_decimal(h.average_price, PRICE_QUANT))
            extra_warnings.append(
                f"Instrument {h.instrument_id} lacks DB market prices; valued at average cost basis"
            )

        inst = inst_map.get(h.instrument_id)
        holdings_payload.append({
            "instrument_id": h.instrument_id,
            "quantity": h.quantity,
            "current_price": cur_px,
            "sector": inst.sector if inst is not None and inst.sector else "Unknown",
        })

        dr_rows = (
            await db.execute(
                select(DailyReturn)
                .where(DailyReturn.instrument_id == h.instrument_id)
                .order_by(DailyReturn.date.asc())
            )
        ).scalars().all()
        valid_drs = [(r.date, float(r.return_1d)) for r in dr_rows if r.return_1d is not None]
        if len(valid_drs) >= 5:
            returns_dict[h.instrument_id] = pd.Series(
                [val for _, val in valid_drs],
                index=pd.Index([dt for dt, _ in valid_drs]),
            )
        elif len(price_rows) >= 6:
            px_ser = pd.Series(
                [float(p.close) for p in price_rows],
                index=pd.Index([p.trading_date for p in price_rows]),
            )
            ret_ser = px_ser.pct_change().dropna()
            if not ret_ser.empty:
                returns_dict[h.instrument_id] = ret_ser

    returns_df = pd.DataFrame(returns_dict).dropna(how="all") if returns_dict else None

    bench_rows = (
        await db.execute(
            select(MarketIndex)
            .where(MarketIndex.name.in_(["NIFTY 50", "NIFTY_50", "^NSEI"]))
            .order_by(MarketIndex.date.asc())
        )
    ).scalars().all()
    benchmark_returns: pd.Series | None = None
    if len(bench_rows) >= 6:
        b_ser = pd.Series(
            [float(b.close) for b in bench_rows],
            index=pd.Index([b.date for b in bench_rows]),
        )
        b_ret = b_ser.pct_change().dropna()
        if not b_ret.empty:
            benchmark_returns = b_ret

    report = risk_engine.compute_portfolio_risk(
        holdings_payload,
        returns_df=returns_df,
        benchmark_returns=benchmark_returns,
        cash_balance=cash_float,
    )
    for w in extra_warnings:
        if w not in report.warnings:
            report.warnings.append(w)
    return report


@risk_router.get("/portfolio/{portfolio_id}", response_model=RiskReport)
async def portfolio_risk(
    portfolio_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        result = await db.execute(
            select(Portfolio).where(Portfolio.id == portfolio_id, Portfolio.user_id == user.id)
        )
        portfolio = result.scalar_one_or_none()
        if not portfolio:
            raise HTTPException(404, "Portfolio not found")
        report = await _build_portfolio_risk_report(db, portfolio)
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        logger.error("Portfolio risk DB query failed", portfolio_id=str(portfolio_id), error=str(exc))
        raise HTTPException(status_code=500, detail="Internal database error") from exc

    combined_warnings = list(dict.fromkeys(report.risk_warnings + report.warnings))
    return RiskReport(
        portfolio_value=report.portfolio_value,
        cash=report.cash,
        invested=report.invested,
        portfolio_volatility=report.portfolio_volatility,
        var_95=report.var_95,
        var_99=report.var_99,
        cvar_95=report.cvar_95,
        max_drawdown=report.max_drawdown,
        current_drawdown=report.current_drawdown,
        sharpe_ratio=report.sharpe_ratio,
        sortino_ratio=report.sortino_ratio,
        beta_vs_nifty=report.beta_vs_nifty,
        sector_exposure=report.sector_exposure,
        concentration=report.concentration,
        cash_yield_assumed=report.data_quality.get("cash_yield_assumed", 0.0),
        data_coverage=report.data_coverage,
        insufficient_evidence=report.insufficient_evidence,
        risk_warnings=combined_warnings,
    )


@risk_router.post("/stress-test")
async def stress_test(
    body: StressTestRequest,
    portfolio_id: UUID | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Run deterministic stress scenario against user's DB portfolio & holdings."""
    target_id = body.portfolio_id or portfolio_id
    try:
        if target_id is not None:
            portfolio = (
                await db.execute(
                    select(Portfolio).where(Portfolio.id == target_id, Portfolio.user_id == user.id)
                )
            ).scalar_one_or_none()
            if portfolio is None:
                raise HTTPException(404, "Portfolio not found")
        else:
            user_ports = (
                await db.execute(select(Portfolio).where(Portfolio.user_id == user.id))
            ).scalars().all()
            if not user_ports:
                return {
                    "scenario": f"Nifty drops {body.nifty_drop_pct}%",
                    "insufficient_evidence": True,
                    "estimated_impact_inr": None,
                    "estimated_impact_pct": None,
                    "warnings": ["No portfolio found for user; create a PAPER portfolio first"],
                }
            if len(user_ports) > 1:
                raise HTTPException(400, "Multiple portfolios found; specify portfolio_id")
            portfolio = user_ports[0]

        report = await _build_portfolio_risk_report(db, portfolio)
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        logger.error("Stress test DB query failed", error=str(exc))
        raise HTTPException(status_code=500, detail="Internal database error") from exc

    warnings = list(dict.fromkeys(report.risk_warnings + report.warnings))
    if report.invested <= 0:
        return {
            "portfolio_id": str(portfolio.id),
            "scenario": f"Nifty drops {body.nifty_drop_pct}%",
            "portfolio_value": report.portfolio_value,
            "cash": report.cash,
            "invested": 0.0,
            "beta_used": None,
            "estimated_impact_inr": 0.0,
            "estimated_impact_pct": 0.0,
            "stressed_portfolio_value": report.cash,
            "insufficient_evidence": False,
            "warnings": warnings,
        }

    if report.beta_vs_nifty is not None:
        beta_used = float(report.beta_vs_nifty)
        insufficient_beta = False
    else:
        beta_used = 1.0
        insufficient_beta = True
        warnings.append(
            "Portfolio beta vs Nifty unavailable; assumed market sensitivity beta=1.0 for stress shock"
        )

    shock_factor = (Decimal(str(body.nifty_drop_pct)) / Decimal("100")) * Decimal(str(beta_used))
    invested_dec = quantize_decimal(report.invested, CASH_QUANT)
    cash_dec = quantize_decimal(report.cash, CASH_QUANT)
    raw_equity_loss = invested_dec * shock_factor
    stressed_equity = max(Decimal("0.00"), quantize_decimal(invested_dec + raw_equity_loss, CASH_QUANT))
    impact_dec = quantize_decimal(stressed_equity - invested_dec, CASH_QUANT)
    stressed_total = quantize_decimal(cash_dec + stressed_equity, CASH_QUANT)
    port_val_dec = quantize_decimal(report.portfolio_value, CASH_QUANT)
    impact_pct = (
        round(float(impact_dec / port_val_dec * Decimal("100")), 2) if port_val_dec > 0 else 0.0
    )

    return {
        "portfolio_id": str(portfolio.id),
        "scenario": f"Nifty drops {body.nifty_drop_pct}%",
        "portfolio_value": float(port_val_dec),
        "cash": float(cash_dec),
        "invested": float(invested_dec),
        "beta_used": round(beta_used, 4),
        "estimated_impact_inr": float(impact_dec),
        "estimated_impact_pct": impact_pct,
        "stressed_portfolio_value": float(stressed_total),
        "insufficient_evidence": insufficient_beta,
        "warnings": warnings,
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
