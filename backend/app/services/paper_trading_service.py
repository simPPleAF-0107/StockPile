"""
StockPile — Transactional Paper Trading & Risk Revalidation Service (Stage 0.5)

Enforces `PAPER`-mode execution (`INR 5,000` default capital), DB-only market
data revalidation via `RiskEngine`, Decimal (`ROUND_HALF_UP`) accounting with
6-decimal statutory charges and 2-decimal cash settlement, PostgreSQL row
locking (`FOR UPDATE`), and structured outcomes committed prior to HTTP error
translation.
"""
from __future__ import annotations

import numbers
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.config import settings
from backend.app.core.market_calendar import IST, IndianMarketCalendar
from backend.app.database.models.audit import AuditLog
from backend.app.database.models.instrument import ExchangeListing, Instrument
from backend.app.database.models.market_data import MarketPrice
from backend.app.database.models.portfolio import Holding, Portfolio, PortfolioSnapshot, TradingMode
from backend.app.database.models.trading import (
    OrderStatus,
    PaperOrder,
    ProposalStatus,
    Side,
    Trade,
    TradeProposal,
)
from backend.app.engines.risk.engine import RiskEngine
from backend.app.portfolio.manager import (
    CASH_QUANT,
    PRICE_QUANT,
    IndianTradingCosts,
    PaperBroker,
    quantize_decimal,
)

logger = structlog.get_logger(__name__)
_CALENDAR = IndianMarketCalendar()


@dataclass(frozen=True)
class ProposalServiceOutcome:
    """Structured domain outcome for proposal create/reject operations."""

    ok: bool
    http_status: int
    proposal: TradeProposal | None = None
    symbol: str | None = None
    detail: str | None = None
    idempotent_replay: bool = False


@dataclass(frozen=True)
class PaperExecutionOutcome:
    """Structured domain outcome for proposal approval & simulated fill."""

    ok: bool
    status: str
    http_status: int
    payload: dict[str, Any] | None = None
    detail: str | None = None
    rejections: list[str] = field(default_factory=list)
    idempotent_replay: bool = False


class PaperTradingPersistenceError(RuntimeError):
    """Raised when an unexpected database failure prevents committing or rolling back."""


def _normalize_idempotency_key(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    if len(cleaned) > 128:
        raise ValueError("Idempotency-Key exceeds maximum length of 128 characters")
    return cleaned


def _to_dec_or_none(val: Any, quant: Decimal) -> Decimal | None:
    if val is None:
        return None
    return quantize_decimal(val, quant)


class PaperTradingService:
    """DB-backed paper trading execution coordinator using strict Decimal accounting."""

    def __init__(
        self,
        *,
        risk_engine: RiskEngine | None = None,
        broker: PaperBroker | None = None,
    ):
        self.risk_engine = risk_engine or RiskEngine()
        self.broker = broker or PaperBroker(cost_model=IndianTradingCosts(flat_brokerage=0.0))

    @staticmethod
    async def _resolve_symbol(db: AsyncSession, instrument_id: int) -> str | None:
        stmt = (
            select(ExchangeListing.symbol)
            .where(ExchangeListing.instrument_id == instrument_id)
            .order_by(ExchangeListing.exchange.asc())
            .limit(1)
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    async def create_proposal(
        self,
        db: AsyncSession,
        *,
        portfolio_id: UUID,
        user_id: UUID,
        instrument_id: int,
        side: str,
        quantity: int,
        entry_price: float,
        stop_loss: float | None = None,
        target_price: float | None = None,
        strategy_name: str = "manual",
        idempotency_key: str | None = None,
    ) -> ProposalServiceOutcome:
        """Create a PENDING paper trade proposal with payload-verified idempotency."""
        try:
            key = _normalize_idempotency_key(idempotency_key)
        except ValueError as exc:
            return ProposalServiceOutcome(ok=False, http_status=422, detail=str(exc))

        if isinstance(quantity, bool) or not isinstance(quantity, numbers.Integral) or int(quantity) <= 0:
            return ProposalServiceOutcome(
                ok=False, http_status=422, detail="Whole-share positive integer quantity required"
            )
        qty = int(quantity)

        try:
            side_enum = Side(side.upper())
            entry_q = quantize_decimal(entry_price, PRICE_QUANT)
            stop_q = _to_dec_or_none(stop_loss, PRICE_QUANT)
            target_q = _to_dec_or_none(target_price, PRICE_QUANT)
        except ValueError as exc:
            return ProposalServiceOutcome(ok=False, http_status=422, detail=f"Invalid proposal values: {exc}")

        if entry_q <= 0:
            return ProposalServiceOutcome(ok=False, http_status=422, detail="entry_price must be > 0")
        if stop_q is not None and stop_q <= 0:
            return ProposalServiceOutcome(ok=False, http_status=422, detail="stop_loss must be > 0")
        if target_q is not None and target_q <= 0:
            return ProposalServiceOutcome(ok=False, http_status=422, detail="target_price must be > 0")
        if side_enum == Side.BUY and stop_q is not None and stop_q >= entry_q:
            return ProposalServiceOutcome(
                ok=False, http_status=422, detail="For BUY proposals, stop_loss must be below entry_price"
            )

        try:
            port_stmt = (
                select(Portfolio)
                .where(Portfolio.id == portfolio_id, Portfolio.user_id == user_id)
                .with_for_update()
            )
            portfolio = (await db.execute(port_stmt)).scalar_one_or_none()
            if portfolio is None:
                return ProposalServiceOutcome(ok=False, http_status=404, detail="Portfolio not found")
            if (
                settings.trading_mode.value != TradingMode.PAPER.value
                or TradingMode(portfolio.trading_mode) != TradingMode.PAPER
            ):
                return ProposalServiceOutcome(
                    ok=False, http_status=403, detail="Only PAPER trading mode is permitted"
                )

            if key is not None:
                existing = (
                    await db.execute(
                        select(TradeProposal).where(
                            TradeProposal.portfolio_id == portfolio_id,
                            TradeProposal.idempotency_key == key,
                        )
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    same_payload = (
                        existing.instrument_id == instrument_id
                        and Side(existing.side) == side_enum
                        and existing.quantity == qty
                        and quantize_decimal(existing.entry_price, PRICE_QUANT) == entry_q
                        and _to_dec_or_none(existing.stop_loss, PRICE_QUANT) == stop_q
                        and _to_dec_or_none(existing.target_price, PRICE_QUANT) == target_q
                        and existing.strategy_name == strategy_name
                    )
                    if not same_payload:
                        return ProposalServiceOutcome(
                            ok=False,
                            http_status=409,
                            detail="Idempotency-Key already used with different proposal parameters",
                        )
                    sym = await self._resolve_symbol(db, existing.instrument_id)
                    return ProposalServiceOutcome(
                        ok=True, http_status=201, proposal=existing, symbol=sym, idempotent_replay=True
                    )

            instrument = (
                await db.execute(select(Instrument).where(Instrument.id == instrument_id))
            ).scalar_one_or_none()
            if instrument is None:
                return ProposalServiceOutcome(ok=False, http_status=404, detail="Instrument not found")
            if not instrument.active:
                return ProposalServiceOutcome(
                    ok=False, http_status=422, detail="Instrument is suspended from trading"
                )

            if side_enum == Side.SELL:
                holding = (
                    await db.execute(
                        select(Holding).where(
                            Holding.portfolio_id == portfolio_id,
                            Holding.instrument_id == instrument_id,
                        )
                    )
                ).scalar_one_or_none()
                if holding is None or holding.quantity < qty:
                    return ProposalServiceOutcome(
                        ok=False,
                        http_status=422,
                        detail="Insufficient holding quantity for SELL proposal; short selling is disabled",
                    )

            proposal = TradeProposal(
                portfolio_id=portfolio_id,
                instrument_id=instrument_id,
                strategy_name=strategy_name,
                side=side_enum,
                quantity=qty,
                entry_price=entry_q,
                stop_loss=stop_q,
                target_price=target_q,
                rationale={"source": "manual", "user_created": True, "mode": "PAPER"},
                idempotency_key=key,
                status=ProposalStatus.PENDING,
                expires_at=datetime.now(UTC) + timedelta(days=2),
            )
            db.add(proposal)
            await db.flush()

            db.add(
                AuditLog(
                    user_id=user_id,
                    action="PROPOSAL_CREATED",
                    entity_type="TradeProposal",
                    entity_id=str(proposal.id),
                    new_value={
                        "portfolio_id": str(portfolio_id),
                        "instrument_id": instrument_id,
                        "side": side_enum.value,
                        "quantity": qty,
                        "entry_price": str(entry_q),
                        "stop_loss": str(stop_q) if stop_q is not None else None,
                        "idempotency_key": key,
                    },
                )
            )
            sym = await self._resolve_symbol(db, instrument_id)
            await db.commit()
            return ProposalServiceOutcome(ok=True, http_status=201, proposal=proposal, symbol=sym)
        except IntegrityError as exc:
            await db.rollback()
            logger.warning("Proposal creation integrity conflict", error=str(exc))
            return ProposalServiceOutcome(
                ok=False,
                http_status=409,
                detail="Duplicate proposal or idempotency key conflict",
            )
        except SQLAlchemyError as exc:
            await db.rollback()
            logger.error("Failed to create trade proposal", error=str(exc))
            raise PaperTradingPersistenceError("Database persistence failed") from exc

    async def reject_proposal(
        self,
        db: AsyncSession,
        *,
        proposal_id: UUID,
        user_id: UUID,
        reason: str,
    ) -> ProposalServiceOutcome:
        """Transition a PENDING proposal cleanly to REJECTED with committed audit trail."""
        try:
            owner_row = (
                await db.execute(
                    select(TradeProposal.portfolio_id)
                    .join(Portfolio, Portfolio.id == TradeProposal.portfolio_id)
                    .where(TradeProposal.id == proposal_id, Portfolio.user_id == user_id)
                )
            ).scalar_one_or_none()
            if owner_row is None:
                return ProposalServiceOutcome(ok=False, http_status=404, detail="Proposal not found")

            await db.execute(
                select(Portfolio).where(Portfolio.id == owner_row).with_for_update()
            )
            proposal = (
                await db.execute(
                    select(TradeProposal)
                    .where(TradeProposal.id == proposal_id)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if proposal is None:
                return ProposalServiceOutcome(ok=False, http_status=404, detail="Proposal not found")

            cur_status = ProposalStatus(proposal.status)
            if cur_status != ProposalStatus.PENDING:
                return ProposalServiceOutcome(
                    ok=False,
                    http_status=409 if cur_status == ProposalStatus.EXECUTED else 400,
                    detail=f"Proposal is {cur_status.value}, not PENDING",
                )

            proposal.status = ProposalStatus.REJECTED
            db.add(
                AuditLog(
                    user_id=user_id,
                    action="PROPOSAL_REJECTED",
                    entity_type="TradeProposal",
                    entity_id=str(proposal.id),
                    old_value={"status": "PENDING"},
                    new_value={"status": "REJECTED", "reason": reason},
                )
            )
            await db.commit()
            return ProposalServiceOutcome(ok=True, http_status=200, proposal=proposal)
        except SQLAlchemyError as exc:
            await db.rollback()
            logger.error("Failed to reject trade proposal", proposal_id=str(proposal_id), error=str(exc))
            raise PaperTradingPersistenceError("Database persistence failed") from exc

    async def approve_and_execute_proposal(
        self,
        db: AsyncSession,
        *,
        proposal_id: UUID,
        user_id: UUID,
        idempotency_key: str | None = None,
    ) -> PaperExecutionOutcome:
        """Lock portfolio/proposal, revalidate live DB risk/market data, and execute atomically."""
        try:
            key = _normalize_idempotency_key(idempotency_key)
        except ValueError as exc:
            return PaperExecutionOutcome(ok=False, status="INVALID_INPUT", http_status=422, detail=str(exc))

        try:
            port_id = (
                await db.execute(
                    select(TradeProposal.portfolio_id)
                    .join(Portfolio, Portfolio.id == TradeProposal.portfolio_id)
                    .where(TradeProposal.id == proposal_id, Portfolio.user_id == user_id)
                )
            ).scalar_one_or_none()
            if port_id is None:
                return PaperExecutionOutcome(
                    ok=False, status="NOT_FOUND", http_status=404, detail="Proposal not found"
                )

            # Consistent lock order across all writers: Portfolio -> TradeProposal -> Holdings
            portfolio = (
                await db.execute(
                    select(Portfolio).where(Portfolio.id == port_id).with_for_update()
                )
            ).scalar_one()
            proposal = (
                await db.execute(
                    select(TradeProposal).where(TradeProposal.id == proposal_id).with_for_update()
                )
            ).scalar_one()

            if (
                settings.trading_mode.value != TradingMode.PAPER.value
                or TradingMode(portfolio.trading_mode) != TradingMode.PAPER
            ):
                return PaperExecutionOutcome(
                    ok=False, status="FORBIDDEN", http_status=403, detail="Only PAPER mode allowed"
                )

            # DB authority check on existing execution before state checks
            existing_order = (
                await db.execute(select(PaperOrder).where(PaperOrder.proposal_id == proposal.id))
            ).scalar_one_or_none()
            if existing_order is not None:
                if (
                    key is not None
                    and existing_order.idempotency_key == key
                    and existing_order.execution_result is not None
                ):
                    replay_payload = dict(existing_order.execution_result)
                    replay_payload["idempotent_replay"] = True
                    return PaperExecutionOutcome(
                        ok=True,
                        status="EXECUTED",
                        http_status=200,
                        payload=replay_payload,
                        idempotent_replay=True,
                    )
                return PaperExecutionOutcome(
                    ok=False,
                    status="CONFLICT",
                    http_status=409,
                    detail="Proposal has already been executed",
                )

            if key is not None:
                key_collision = (
                    await db.execute(
                        select(PaperOrder).where(
                            PaperOrder.portfolio_id == portfolio.id,
                            PaperOrder.idempotency_key == key,
                        )
                    )
                ).scalar_one_or_none()
                if key_collision is not None:
                    return PaperExecutionOutcome(
                        ok=False,
                        status="CONFLICT",
                        http_status=409,
                        detail="Idempotency-Key already used by another proposal in this portfolio",
                    )

            cur_status = ProposalStatus(proposal.status)
            if cur_status == ProposalStatus.EXECUTED:
                return PaperExecutionOutcome(
                    ok=False, status="CONFLICT", http_status=409, detail="Proposal already executed"
                )
            if cur_status != ProposalStatus.PENDING:
                return PaperExecutionOutcome(
                    ok=False,
                    status="INVALID_STATE",
                    http_status=400,
                    detail=f"Proposal is {cur_status.value}, not PENDING",
                )

            now_utc = datetime.now(UTC)
            exp = (
                (
                    proposal.expires_at
                    if proposal.expires_at.tzinfo is not None
                    else proposal.expires_at.replace(tzinfo=UTC)
                )
                if proposal.expires_at is not None
                else None
            )
            if exp is None or exp < now_utc:
                proposal.status = ProposalStatus.EXPIRED
                db.add(
                    AuditLog(
                        user_id=user_id,
                        action="PROPOSAL_EXPIRED",
                        entity_type="TradeProposal",
                        entity_id=str(proposal.id),
                        old_value={"status": "PENDING"},
                        new_value={
                            "status": "EXPIRED",
                            "reason": "missing_expires_at" if exp is None else "expired",
                        },
                    )
                )
                await db.commit()
                return PaperExecutionOutcome(
                    ok=False,
                    status="EXPIRED",
                    http_status=400,
                    detail="Proposal has expired" if exp is not None else "Proposal is missing expires_at",
                )

            instrument = (
                await db.execute(select(Instrument).where(Instrument.id == proposal.instrument_id))
            ).scalar_one_or_none()
            if instrument is None:
                return PaperExecutionOutcome(
                    ok=False, status="NOT_FOUND", http_status=404, detail="Instrument not found"
                )
            symbol_label = await self._resolve_symbol(db, instrument.id) or str(instrument.id)

            price_rows = (
                await db.execute(
                    select(MarketPrice)
                    .where(MarketPrice.instrument_id == instrument.id)
                    .order_by(desc(MarketPrice.trading_date))
                    .limit(20)
                )
            ).scalars().all()

            holdings = (
                await db.execute(
                    select(Holding)
                    .where(Holding.portfolio_id == portfolio.id)
                    .order_by(Holding.id.asc())
                    .with_for_update()
                )
            ).scalars().all()
            holding_by_inst = {h.instrument_id: h for h in holdings}
            target_holding = holding_by_inst.get(instrument.id)

            async def _commit_risk_rejection(rejections: list[str], age_days: int | None = None, live_px: Decimal | None = None) -> PaperExecutionOutcome:
                db.add(
                    AuditLog(
                        user_id=user_id,
                        action="RISK_GATE_REJECTED",
                        entity_type="TradeProposal",
                        entity_id=str(proposal.id),
                        new_value={
                            "portfolio_id": str(portfolio.id),
                            "instrument_id": instrument.id,
                            "side": Side(proposal.side).value,
                            "quantity": proposal.quantity,
                            "live_price": str(live_px) if live_px is not None else None,
                            "data_age_days": age_days,
                            "rejections": rejections,
                        },
                    )
                )
                await db.commit()
                return PaperExecutionOutcome(
                    ok=False,
                    status="REJECTED",
                    http_status=422,
                    detail="; ".join(rejections),
                    rejections=rejections,
                )

            if not price_rows:
                return await _commit_risk_rejection(
                    [f"Missing DB market price history for {symbol_label}"]
                )

            latest_bar = price_rows[0]
            try:
                live_price = quantize_decimal(latest_bar.close, PRICE_QUANT)
            except ValueError:
                return await _commit_risk_rejection(["Invalid non-finite latest market price in DB"])

            if live_price <= 0:
                return await _commit_risk_rejection([f"Invalid market price {live_price} in DB"])

            today_ist = datetime.now(IST).date()
            if latest_bar.trading_date > today_ist:
                data_age_days = (today_ist - latest_bar.trading_date).days
            else:
                data_age_days = _CALENDAR.trading_days_count(
                    latest_bar.trading_date + timedelta(days=1), today_ist
                )

            avg_vol_20: float | None = (
                float(sum(int(r.volume) for r in price_rows) / 20)
                if len(price_rows) >= 20
                else None
            )

            # Live mark-to-market across all current holdings using DB prices
            cash_bal = quantize_decimal(portfolio.cash_balance, CASH_QUANT)
            held_inst_ids = list(holding_by_inst.keys())
            held_sectors: dict[int, str] = {}
            held_prices: dict[int, Decimal] = {instrument.id: live_price}
            if held_inst_ids:
                inst_rows = (
                    await db.execute(select(Instrument).where(Instrument.id.in_(held_inst_ids)))
                ).scalars().all()
                held_sectors = {i.id: (i.sector or "") for i in inst_rows}
                for iid in held_inst_ids:
                    if iid == instrument.id:
                        continue
                    px = (
                        await db.execute(
                            select(MarketPrice.close)
                            .where(MarketPrice.instrument_id == iid)
                            .order_by(desc(MarketPrice.trading_date))
                            .limit(1)
                        )
                    ).scalar_one_or_none()
                    if px is not None:
                        held_prices[iid] = quantize_decimal(px, PRICE_QUANT)

            invested_val = Decimal("0.00")
            existing_stock_val = Decimal("0.00")
            existing_sector_val = Decimal("0.00")
            target_sector = (instrument.sector or "").strip()
            for iid, h in holding_by_inst.items():
                mark_px = held_prices.get(iid)
                if mark_px is not None:
                    pos_val = quantize_decimal(mark_px * Decimal(h.quantity), CASH_QUANT)
                elif Decimal(h.cost_basis) > Decimal("0"):
                    pos_val = quantize_decimal(h.cost_basis, CASH_QUANT)
                else:
                    pos_val = quantize_decimal(
                        quantize_decimal(h.average_price, PRICE_QUANT) * Decimal(h.quantity), CASH_QUANT
                    )
                invested_val += pos_val
                if iid == instrument.id:
                    existing_stock_val += pos_val
                if target_sector and held_sectors.get(iid, "").strip() == target_sector:
                    existing_sector_val += pos_val

            portfolio_value = quantize_decimal(cash_bal + invested_val, CASH_QUANT)

            snap_vals = (
                await db.execute(
                    select(PortfolioSnapshot.total_value)
                    .where(PortfolioSnapshot.portfolio_id == portfolio.id)
                )
            ).scalars().all()
            peak_equity = max(
                [quantize_decimal(portfolio.initial_capital, CASH_QUANT)]
                + [quantize_decimal(v, CASH_QUANT) for v in snap_vals]
            )
            current_drawdown = (
                float((portfolio_value - peak_equity) / peak_equity)
                if peak_equity > 0 and portfolio_value < peak_equity
                else 0.0
            )

            qty = int(proposal.quantity)
            side_enum = Side(proposal.side)
            if isinstance(proposal.quantity, bool) or qty <= 0:
                return await _commit_risk_rejection(
                    ["Whole-share positive integer quantity required"], data_age_days, live_price
                )

            if side_enum == Side.BUY:
                stop_val = float(proposal.stop_loss) if proposal.stop_loss is not None else None
                risk_check = self.risk_engine.validate_trade(
                    portfolio_value=float(portfolio_value),
                    cash_balance=float(cash_bal),
                    entry_price=float(live_price),
                    stop_loss=stop_val,
                    quantity=qty,
                    sector=target_sector,
                    # RiskEngine.validate_trade expects existing exposures in INR, not ratios
                    current_sector_exposure=float(existing_sector_val),
                    current_stock_allocation=float(existing_stock_val),
                    current_drawdown=current_drawdown,
                    data_age_days=data_age_days,
                    is_suspended=not instrument.active,
                    avg_daily_volume=avg_vol_20,
                )
                rejections = list(risk_check.rejections)
                exec_res = self.broker.execute_buy_decimal(symbol_label, qty, live_price)
                cash_after_check = quantize_decimal(cash_bal - exec_res.net_amount, CASH_QUANT)
                min_reserve = quantize_decimal(
                    portfolio_value * Decimal(str(self.risk_engine.min_cash_reserve)), CASH_QUANT
                )
                if cash_after_check < Decimal("0.00"):
                    rejections.append(
                        f"Insufficient cash after slippage and charges: need INR {exec_res.net_amount}, have INR {cash_bal}"
                    )
                elif cash_after_check < min_reserve:
                    rejections.append(
                        f"Cash after slippage and charges (INR {cash_after_check}) breaches reserve INR {min_reserve}"
                    )
                if not risk_check.passed or rejections:
                    return await _commit_risk_rejection(
                        list(dict.fromkeys(rejections)), data_age_days, live_price
                    )
            else:
                sell_rejections: list[str] = []
                if not instrument.active:
                    sell_rejections.append("Instrument is suspended from trading")
                if data_age_days < 0 or data_age_days > 2:
                    sell_rejections.append(f"Market data age {data_age_days} days invalid (max 2)")
                if avg_vol_20 is None:
                    sell_rejections.append("Missing liquidity data: 20 sessions avg_daily_volume required")
                elif avg_vol_20 < 10_000.0:
                    sell_rejections.append(
                        f"Insufficient liquidity: avg daily volume {avg_vol_20:,.0f} (< 10,000)"
                    )
                if target_holding is None or target_holding.quantity < qty:
                    sell_rejections.append(
                        "Insufficient holding quantity for SELL order; short selling is disabled"
                    )
                if sell_rejections:
                    return await _commit_risk_rejection(sell_rejections, data_age_days, live_price)
                exec_res = self.broker.execute_sell_decimal(symbol_label, qty, live_price)

            # ── Atomic Order, Trade, Holding & Portfolio Ledger Updates ──
            order = PaperOrder(
                portfolio_id=portfolio.id,
                proposal_id=proposal.id,
                side=side_enum,
                quantity=qty,
                order_price=exec_res.order_price,
                fill_price=exec_res.fill_price,
                fill_quantity=qty,
                status=OrderStatus.FILLED,
                charges=exec_res.charges.as_str_dict(),
                idempotency_key=key,
                filled_at=now_utc,
            )
            db.add(order)
            await db.flush()

            old_cash = cash_bal
            trade_realized_pnl: Decimal | None = None
            holding_snapshot: dict[str, Any] | None = None

            if side_enum == Side.BUY:
                new_cash = quantize_decimal(cash_bal - exec_res.net_amount, CASH_QUANT)
                portfolio.cash_balance = new_cash
                if target_holding is not None:
                    new_qty = target_holding.quantity + qty
                    new_basis = quantize_decimal(
                        Decimal(target_holding.cost_basis) + exec_res.net_amount, CASH_QUANT
                    )
                    new_avg = quantize_decimal(new_basis / Decimal(new_qty), PRICE_QUANT)
                    cur_val = quantize_decimal(live_price * Decimal(new_qty), CASH_QUANT)
                    target_holding.quantity = new_qty
                    target_holding.cost_basis = new_basis
                    target_holding.average_price = new_avg
                    target_holding.current_value = cur_val
                    target_holding.unrealized_pnl = quantize_decimal(cur_val - new_basis, CASH_QUANT)
                    h_row = target_holding
                else:
                    new_avg = quantize_decimal(exec_res.net_amount / Decimal(qty), PRICE_QUANT)
                    cur_val = quantize_decimal(live_price * Decimal(qty), CASH_QUANT)
                    h_row = Holding(
                        portfolio_id=portfolio.id,
                        instrument_id=instrument.id,
                        quantity=qty,
                        average_price=new_avg,
                        cost_basis=exec_res.net_amount,
                        current_value=cur_val,
                        unrealized_pnl=quantize_decimal(cur_val - exec_res.net_amount, CASH_QUANT),
                    )
                    db.add(h_row)
                    await db.flush()
                holding_snapshot = {
                    "instrument_id": h_row.instrument_id,
                    "symbol": symbol_label,
                    "quantity": h_row.quantity,
                    "average_price": float(h_row.average_price),
                    "cost_basis": float(h_row.cost_basis),
                    "current_value": float(h_row.current_value) if h_row.current_value is not None else None,
                    "unrealized_pnl": float(h_row.unrealized_pnl) if h_row.unrealized_pnl is not None else None,
                }
            else:
                assert target_holding is not None
                old_qty = target_holding.quantity
                old_basis = quantize_decimal(target_holding.cost_basis, CASH_QUANT)
                if qty == old_qty:
                    allocated_basis = old_basis
                    trade_realized_pnl = quantize_decimal(
                        exec_res.net_amount - allocated_basis, CASH_QUANT
                    )
                    await db.delete(target_holding)
                    holding_snapshot = None
                else:
                    allocated_basis = quantize_decimal(
                        (old_basis * Decimal(qty)) / Decimal(old_qty), CASH_QUANT
                    )
                    remaining_basis = quantize_decimal(old_basis - allocated_basis, CASH_QUANT)
                    remaining_qty = old_qty - qty
                    trade_realized_pnl = quantize_decimal(
                        exec_res.net_amount - allocated_basis, CASH_QUANT
                    )
                    new_avg = quantize_decimal(remaining_basis / Decimal(remaining_qty), PRICE_QUANT)
                    cur_val = quantize_decimal(live_price * Decimal(remaining_qty), CASH_QUANT)
                    target_holding.quantity = remaining_qty
                    target_holding.cost_basis = remaining_basis
                    target_holding.average_price = new_avg
                    target_holding.current_value = cur_val
                    target_holding.unrealized_pnl = quantize_decimal(
                        cur_val - remaining_basis, CASH_QUANT
                    )
                    holding_snapshot = {
                        "instrument_id": target_holding.instrument_id,
                        "symbol": symbol_label,
                        "quantity": remaining_qty,
                        "average_price": float(new_avg),
                        "cost_basis": float(remaining_basis),
                        "current_value": float(cur_val),
                        "unrealized_pnl": float(target_holding.unrealized_pnl),
                    }

                new_cash = quantize_decimal(cash_bal + exec_res.net_amount, CASH_QUANT)
                portfolio.cash_balance = new_cash
                portfolio.realized_pnl = quantize_decimal(
                    Decimal(portfolio.realized_pnl) + trade_realized_pnl, CASH_QUANT
                )

            trade = Trade(
                order_id=order.id,
                quantity=qty,
                fill_price=exec_res.fill_price,
                brokerage=exec_res.charges.brokerage,
                stt=exec_res.charges.stt,
                exchange_charges=exec_res.charges.exchange_charges,
                sebi_fee=exec_res.charges.sebi_fee,
                gst=exec_res.charges.gst,
                stamp_duty=exec_res.charges.stamp_duty,
                total_charges=exec_res.charges.total,
                net_amount=exec_res.net_amount,
                realized_pnl=trade_realized_pnl,
            )
            db.add(trade)
            await db.flush()

            proposal.status = ProposalStatus.EXECUTED

            result_payload: dict[str, Any] = {
                "status": "EXECUTED",
                "proposal_id": str(proposal.id),
                "portfolio_id": str(portfolio.id),
                "idempotent_replay": False,
                "order": {
                    "id": order.id,
                    "side": side_enum.value,
                    "quantity": qty,
                    "order_price": float(exec_res.order_price),
                    "fill_price": float(exec_res.fill_price),
                    "status": "FILLED",
                    "charges": exec_res.charges.as_dict(),
                    "idempotency_key": key,
                    "filled_at": now_utc.isoformat(),
                },
                "trade": {
                    "id": trade.id,
                    "order_id": order.id,
                    "quantity": qty,
                    "fill_price": float(exec_res.fill_price),
                    "brokerage": float(exec_res.charges.brokerage),
                    "stt": float(exec_res.charges.stt),
                    "exchange_charges": float(exec_res.charges.exchange_charges),
                    "sebi_fee": float(exec_res.charges.sebi_fee),
                    "gst": float(exec_res.charges.gst),
                    "stamp_duty": float(exec_res.charges.stamp_duty),
                    "total_charges": float(exec_res.charges.total),
                    "net_amount": float(exec_res.net_amount),
                    "realized_pnl": float(trade_realized_pnl) if trade_realized_pnl is not None else None,
                },
                "portfolio": {
                    "cash_balance_before": float(old_cash),
                    "cash_balance": float(portfolio.cash_balance),
                    "realized_pnl": float(portfolio.realized_pnl),
                },
                "holding": holding_snapshot,
            }
            order.execution_result = result_payload

            db.add_all([
                AuditLog(
                    user_id=user_id,
                    action="PROPOSAL_APPROVED",
                    entity_type="TradeProposal",
                    entity_id=str(proposal.id),
                    old_value={"status": "PENDING"},
                    new_value={"status": "EXECUTED", "live_price": str(live_price)},
                ),
                AuditLog(
                    user_id=user_id,
                    action="ORDER_FILLED",
                    entity_type="PaperOrder",
                    entity_id=str(order.id),
                    new_value={
                        "proposal_id": str(proposal.id),
                        "side": side_enum.value,
                        "quantity": qty,
                        "fill_price": str(exec_res.fill_price),
                        "idempotency_key": key,
                    },
                ),
                AuditLog(
                    user_id=user_id,
                    action="TRADE_EXECUTED",
                    entity_type="Trade",
                    entity_id=str(trade.id),
                    new_value={
                        "order_id": order.id,
                        "net_amount": str(exec_res.net_amount),
                        "total_charges": str(exec_res.charges.total),
                        "realized_pnl": str(trade_realized_pnl) if trade_realized_pnl is not None else None,
                    },
                ),
            ])
            await db.commit()
            return PaperExecutionOutcome(
                ok=True,
                status="EXECUTED",
                http_status=200,
                payload=result_payload,
            )
        except IntegrityError as exc:
            await db.rollback()
            logger.warning("Execution uniqueness conflict", proposal_id=str(proposal_id), error=str(exc))
            if key is not None:
                replay_order = (
                    await db.execute(
                        select(PaperOrder).where(
                            PaperOrder.proposal_id == proposal_id,
                            PaperOrder.idempotency_key == key,
                        )
                    )
                ).scalar_one_or_none()
                if replay_order is not None and replay_order.execution_result is not None:
                    replay_payload = dict(replay_order.execution_result)
                    replay_payload["idempotent_replay"] = True
                    return PaperExecutionOutcome(
                        ok=True,
                        status="EXECUTED",
                        http_status=200,
                        payload=replay_payload,
                        idempotent_replay=True,
                    )
            return PaperExecutionOutcome(
                ok=False,
                status="CONFLICT",
                http_status=409,
                detail="Proposal execution conflicted with an existing order or idempotency key",
            )
        except SQLAlchemyError as exc:
            await db.rollback()
            logger.error("Paper execution failed", proposal_id=str(proposal_id), error=str(exc))
            raise PaperTradingPersistenceError("Database execution failed") from exc
