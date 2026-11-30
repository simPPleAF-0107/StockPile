"""
StockPile — Stage 1.3 Execution Simulator, Corporate-Action Replay & FIFO Ledger

Implements:
- Chronological pre-open corporate-action replay (same-day dividends on pre-split
  holdings before split/bonus scaling, fractional share cash-in-lieu with
  proportional cost-basis reduction, and fail-closed RIGHTS/MERGER checks).
- Ex-date dividend receivable recognition in NAV followed by credit-date cash settlement.
- Configurable T+N (`settlement_lag_days = 1` default) sell proceeds settlement.
- Strict causal next-open execution (`SELL` before `BUY`), causal circuit/ADV/volume/
  suspension gates, optional `RiskEngine` validation, and FIFO lot accounting.
"""
from __future__ import annotations

from datetime import date
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any

from backend.app.core.market_calendar import IndianMarketCalendar
from backend.app.database.models.market_data import CorporateActionType
from backend.app.engines.risk.engine import RiskEngine
from backend.app.portfolio.manager import CASH_QUANT, FEE_QUANT, PRICE_QUANT, quantize_decimal

from .costs import CostBreakdown, CostSchedule, SlippageModel
from .data_loader import PointInTimeMarketView
from .types import (
    BacktestConfig,
    CorporateActionEvent,
    DividendReceivable,
    ExitReason,
    FIFOTradeRecord,
    HistoricalDataset,
    OrderEvent,
    OrderRejectReason,
    PendingOrder,
    PositionLot,
    PriceBar,
)

_CALENDAR = IndianMarketCalendar()
_FACTOR_Q = Decimal("0.00000001")


class UnresolvedBacktestError(RuntimeError):
    """Raised when a fail-closed event (RIGHTS/MERGER or unpriced delisting) aborts the run."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.details = details or {}


def _advance_trading_days(
    session_idx: int,
    lag_days: int,
    sessions: list[date],
) -> date:
    if lag_days <= 0:
        return sessions[session_idx]
    target_idx = session_idx + lag_days
    if target_idx < len(sessions):
        return sessions[target_idx]
    cur = sessions[-1]
    remaining = target_idx - (len(sessions) - 1)
    for _ in range(remaining):
        cur = _CALENDAR.next_trading_day(cur)
    return cur


class PortfolioLedger:
    """Exact Decimal portfolio accounting with FIFO lots, T+N settlement, and dividend receivables."""

    def __init__(
        self,
        initial_capital: Decimal,
        *,
        settlement_lag_days: int = 1,
        credit_dividend_on_record_date: bool = True,
    ) -> None:
        if settlement_lag_days < 0:
            raise ValueError("settlement_lag_days must be >= 0")
        self.initial_capital = quantize_decimal(initial_capital, CASH_QUANT)
        if self.initial_capital <= Decimal("0"):
            raise ValueError("initial_capital must be strictly positive")

        self.settlement_lag_days = settlement_lag_days
        self.credit_dividend_on_record_date = credit_dividend_on_record_date

        self.settled_cash: Decimal = self.initial_capital
        self.unsettled_proceeds: list[tuple[date, Decimal]] = []
        self.dividend_receivables: list[DividendReceivable] = []

        self.lots_by_instrument: dict[int, list[PositionLot]] = {}
        self.closed_trades: list[FIFOTradeRecord] = []
        self.order_events: list[OrderEvent] = []
        self.corporate_action_logs: list[dict[str, Any]] = []
        self.dividend_events: list[dict[str, Any]] = []

        self.realized_pnl: Decimal = Decimal("0.00")
        self.total_charges: Decimal = Decimal("0.000000")
        self.total_slippage: Decimal = Decimal("0.000000")
        self.total_dividends: Decimal = Decimal("0.00")
        self.total_gross_turnover: Decimal = Decimal("0.00")
        self._next_lot_id = 1
        self._last_known_close: dict[int, Decimal] = {}

    @property
    def unsettled_cash(self) -> Decimal:
        return quantize_decimal(
            sum((amt for _, amt in self.unsettled_proceeds), Decimal("0.00")),
            CASH_QUANT,
        )

    @property
    def total_cash_balance(self) -> Decimal:
        return quantize_decimal(self.settled_cash + self.unsettled_cash, CASH_QUANT)

    @property
    def total_dividend_receivable(self) -> Decimal:
        return quantize_decimal(
            sum((d.cash_credit_inr for d in self.dividend_receivables), Decimal("0.00")),
            CASH_QUANT,
        )

    def held_quantity(self, instrument_id: int) -> int:
        return sum(lot.remaining_quantity for lot in self.lots_by_instrument.get(instrument_id, ()))

    def settle_due_balances(self, trading_date: date) -> Decimal:
        """Move due sell proceeds and dividend receivables into settled cash on `trading_date`."""
        still_unsettled: list[tuple[date, Decimal]] = []
        for settle_d, amt in self.unsettled_proceeds:
            if settle_d <= trading_date:
                self.settled_cash = quantize_decimal(self.settled_cash + amt, CASH_QUANT)
            else:
                still_unsettled.append((settle_d, amt))
        self.unsettled_proceeds = still_unsettled

        still_recv: list[DividendReceivable] = []
        settled_div = Decimal("0.00")
        for rec in self.dividend_receivables:
            if rec.credit_date <= trading_date:
                self.settled_cash = quantize_decimal(self.settled_cash + rec.cash_credit_inr, CASH_QUANT)
                settled_div = quantize_decimal(settled_div + rec.cash_credit_inr, CASH_QUANT)
            else:
                still_recv.append(rec)
        self.dividend_receivables = still_recv
        return settled_div

    def apply_corporate_actions_pre_open(
        self,
        *,
        prev_session: date | None,
        trading_date: date,
        dataset: HistoricalDataset,
        include_synthetic: bool,
        pending_orders: list[PendingOrder],
    ) -> list[PendingOrder]:
        """Replay corporate actions in `(prev_session, trading_date]` before `trading_date` open.

        Order of operations on the same `ex_date`:
        1. Validate fail-closed on `RIGHTS`/`MERGER` if encountered.
        2. Credit `DIVIDEND` entitlements onto pre-split holdings.
        3. Apply `SPLIT`/`BONUS` quantity & basis adjustments across aggregate holdings
           and FIFO lots, plus scale pending orders crossing `ex_date`.
        """
        if prev_session is None:
            return pending_orders

        due_actions: list[CorporateActionEvent] = []
        for iid, acts in dataset.corporate_actions_by_instrument.items():
            for act in acts:
                if act.is_synthetic and not include_synthetic:
                    continue
                if prev_session < act.ex_date <= trading_date:
                    due_actions.append(act)

        if not due_actions:
            return pending_orders

        # Same-day dividend strictly precedes split/bonus scaling
        due_actions.sort(
            key=lambda a: (
                a.ex_date,
                0 if a.action_type == CorporateActionType.DIVIDEND.value else 1,
                a.instrument_id,
                a.action_type,
            )
        )

        active_orders = list(pending_orders)

        for act in due_actions:
            iid = act.instrument_id
            meta = dataset.instruments.get(iid)
            sym = meta.symbol if meta is not None else str(iid)
            atype = act.action_type

            if atype in (CorporateActionType.RIGHTS.value, CorporateActionType.MERGER.value):
                raise UnresolvedBacktestError(
                    f"Unsupported corporate action {atype} for {sym} (instrument_id={iid}) on ex_date={act.ex_date}",
                    details={
                        "reason": OrderRejectReason.UNSUPPORTED_ACTION.value,
                        "instrument_id": iid,
                        "symbol": sym,
                        "action_type": atype,
                        "ex_date": act.ex_date.isoformat(),
                    },
                )

            if atype == CorporateActionType.SYMBOL_CHANGE.value:
                self.corporate_action_logs.append(
                    {
                        "instrument_id": iid,
                        "symbol": sym,
                        "action_type": atype,
                        "ex_date": act.ex_date.isoformat(),
                        "notes": act.notes,
                    }
                )
                continue

            if atype == CorporateActionType.DIVIDEND.value:
                eligible_shares = self.held_quantity(iid)
                if eligible_shares <= 0 or act.cash_amount is None or act.cash_amount <= Decimal("0"):
                    continue
                dps = quantize_decimal(act.cash_amount, PRICE_QUANT)
                cash_credit = quantize_decimal(Decimal(eligible_shares) * dps, CASH_QUANT)
                credit_date = (
                    act.record_date
                    if (self.credit_dividend_on_record_date and act.record_date is not None)
                    else act.ex_date
                )
                recv = DividendReceivable(
                    instrument_id=iid,
                    symbol=sym,
                    ex_date=act.ex_date,
                    credit_date=credit_date,
                    eligible_shares=eligible_shares,
                    dividend_per_share=dps,
                    cash_credit_inr=cash_credit,
                )
                if credit_date <= trading_date:
                    self.settled_cash = quantize_decimal(self.settled_cash + cash_credit, CASH_QUANT)
                else:
                    self.dividend_receivables.append(recv)
                self.total_dividends = quantize_decimal(self.total_dividends + cash_credit, CASH_QUANT)
                self.dividend_events.append(
                    {
                        "instrument_id": iid,
                        "symbol": sym,
                        "ex_date": act.ex_date.isoformat(),
                        "credit_date": credit_date.isoformat(),
                        "eligible_shares": eligible_shares,
                        "dividend_per_share": str(dps),
                        "cash_credit_inr": str(cash_credit),
                        "settled_immediately": credit_date <= trading_date,
                        "policy": "ex_date_minus_one_holding-v1.0",
                    }
                )
                continue

            if atype in (CorporateActionType.SPLIT.value, CorporateActionType.BONUS.value):
                assert act.ratio_numerator is not None and act.ratio_denominator is not None
                ratio = act.ratio_numerator / act.ratio_denominator
                if not ratio.is_finite() or ratio <= Decimal("0"):
                    raise UnresolvedBacktestError(
                        f"Invalid {atype} ratio for {sym} on {act.ex_date}",
                        details={"instrument_id": iid, "action_type": atype, "ex_date": act.ex_date.isoformat()},
                    )

                # Update causal cached close price for MTM continuity
                if iid in self._last_known_close:
                    self._last_known_close[iid] = quantize_decimal(
                        self._last_known_close[iid] / ratio, PRICE_QUANT
                    )

                lots = self.lots_by_instrument.get(iid, [])
                if lots:
                    self._apply_split_to_lots(
                        instrument_id=iid,
                        symbol=sym,
                        action=act,
                        ratio=ratio,
                        dataset=dataset,
                        trading_date=trading_date,
                    )

                # Scale pending orders crossing ex_date cleanly
                next_orders: list[PendingOrder] = []
                for order in active_orders:
                    if order.instrument_id != iid:
                        next_orders.append(order)
                        continue
                    if order.side == "SELL" and order.close_position:
                        new_q = self.held_quantity(iid)
                    else:
                        new_q = int((Decimal(order.quantity) * ratio).to_integral_value(rounding=ROUND_FLOOR))
                    if new_q <= 0:
                        self.order_events.append(
                            OrderEvent(
                                trading_date=trading_date,
                                signal_date=order.signal_date,
                                instrument_id=iid,
                                symbol=sym,
                                side=order.side,
                                requested_quantity=order.quantity,
                                filled_quantity=0,
                                status="CANCELLED",
                                reason_code=OrderRejectReason.UNSUPPORTED_ACTION.value,
                                detail=f"{atype} on {act.ex_date} reduced pending order quantity to 0",
                            )
                        )
                        continue
                    order.quantity = new_q
                    order.signal_close = quantize_decimal(order.signal_close / ratio, PRICE_QUANT)
                    if order.stop_loss is not None:
                        order.stop_loss = quantize_decimal(order.stop_loss / ratio, PRICE_QUANT)
                    if order.target_price is not None:
                        order.target_price = quantize_decimal(order.target_price / ratio, PRICE_QUANT)
                    if order.causal_adv_20 is not None:
                        order.causal_adv_20 = order.causal_adv_20 * ratio
                    order.split_factor_applied = order.split_factor_applied * ratio
                    next_orders.append(order)
                active_orders = next_orders

        return active_orders

    def _apply_split_to_lots(
        self,
        *,
        instrument_id: int,
        symbol: str,
        action: CorporateActionEvent,
        ratio: Decimal,
        dataset: HistoricalDataset,
        trading_date: date,
    ) -> None:
        lots = self.lots_by_instrument[instrument_id]
        old_total_qty = sum(lot.remaining_quantity for lot in lots)
        old_total_basis = quantize_decimal(
            sum((lot.remaining_cost_basis for lot in lots), Decimal("0.00")), CASH_QUANT
        )
        exact_new_total = Decimal(old_total_qty) * ratio
        new_total_qty = int(exact_new_total.to_integral_value(rounding=ROUND_FLOOR))
        frac_shares = exact_new_total - Decimal(new_total_qty)

        ref_price = self._resolve_post_split_reference_price(
            instrument_id=instrument_id,
            ex_date=action.ex_date,
            trading_date=trading_date,
            ratio=ratio,
            dataset=dataset,
        )

        if new_total_qty == 0:
            # Extreme reverse split liquidated whole position to fractional cash-in-lieu
            if ref_price is None:
                raise UnresolvedBacktestError(
                    f"Cannot value reverse-split fractional liquidation for {symbol} on {action.ex_date}",
                    details={"instrument_id": instrument_id, "symbol": symbol, "ex_date": action.ex_date.isoformat()},
                )
            frac_cash = quantize_decimal(frac_shares * ref_price, CASH_QUANT)
            self.settled_cash = quantize_decimal(self.settled_cash + frac_cash, CASH_QUANT)
            total_pnl_delta = quantize_decimal(frac_cash - old_total_basis, CASH_QUANT)
            self.realized_pnl = quantize_decimal(self.realized_pnl + total_pnl_delta, CASH_QUANT)

            running_cash = Decimal("0.00")
            for idx, lot in enumerate(lots):
                is_last = idx == len(lots) - 1
                cash_slice = (
                    quantize_decimal(frac_cash - running_cash, CASH_QUANT)
                    if is_last
                    else quantize_decimal(frac_cash * Decimal(lot.remaining_quantity) / Decimal(old_total_qty), CASH_QUANT)
                )
                running_cash = quantize_decimal(running_cash + cash_slice, CASH_QUANT)
                lot_pnl = quantize_decimal(cash_slice - lot.remaining_cost_basis, CASH_QUANT)
                adj_entry = quantize_decimal(lot.raw_entry_price / (lot.cumulative_split_factor * ratio), PRICE_QUANT)
                self.closed_trades.append(
                    FIFOTradeRecord(
                        instrument_id=instrument_id,
                        symbol=symbol,
                        side="BUY",
                        signal_date=lot.signal_date,
                        entry_date=lot.entry_date,
                        exit_date=trading_date,
                        raw_entry_price=lot.raw_entry_price,
                        entry_price=adj_entry,
                        exit_price=ref_price,
                        entry_quantity=lot.entry_quantity,
                        quantity=lot.remaining_quantity,
                        split_factor=(lot.cumulative_split_factor * ratio).quantize(_FACTOR_Q, rounding=ROUND_HALF_UP),
                        remaining_cost_basis=lot.remaining_cost_basis,
                        pnl=lot_pnl,
                        charges=lot.entry_charges_remaining,
                        slippage=lot.entry_slippage_remaining,
                        brokerage=lot.entry_brokerage_remaining,
                        stt=lot.entry_stt_remaining,
                        exchange_charges=lot.entry_exchange_charges_remaining,
                        sebi_fee=lot.entry_sebi_fee_remaining,
                        gst=lot.entry_gst_remaining,
                        stamp_duty=lot.entry_stamp_duty_remaining,
                        other_charges=lot.entry_other_charges_remaining,
                        holding_days=(trading_date - lot.entry_date).days,
                        exit_reason=ExitReason.FORCED_DELISTING.value,
                        signal_score=lot.signal_score,
                    )
                )
            self.lots_by_instrument.pop(instrument_id, None)
            self.corporate_action_logs.append(
                {
                    "instrument_id": instrument_id,
                    "symbol": symbol,
                    "action_type": action.action_type,
                    "ex_date": action.ex_date.isoformat(),
                    "ratio": str(ratio.quantize(_FACTOR_Q, rounding=ROUND_HALF_UP)),
                    "old_qty": old_total_qty,
                    "new_qty": 0,
                    "fractional_shares": str(frac_shares),
                    "fractional_cash_inr": str(frac_cash),
                }
            )
            return

        # Distribute whole `new_total_qty` across FIFO lots via largest-remainder
        lot_floors: list[int] = []
        lot_rems: list[tuple[Decimal, int]] = []
        for idx, lot in enumerate(lots):
            exact_q = Decimal(lot.remaining_quantity) * ratio
            fl = int(exact_q.to_integral_value(rounding=ROUND_FLOOR))
            lot_floors.append(fl)
            lot_rems.append((exact_q - Decimal(fl), -idx))
        extra_shares = new_total_qty - sum(lot_floors)
        if extra_shares > 0:
            ranked = sorted(range(len(lots)), key=lambda idx: lot_rems[idx], reverse=True)
            for idx in ranked[:extra_shares]:
                lot_floors[idx] += 1

        frac_cash = Decimal("0.00")
        frac_basis = Decimal("0.00")
        if frac_shares > Decimal("0"):
            if ref_price is None:
                raise UnresolvedBacktestError(
                    f"Cannot compute fractional cash-in-lieu for {symbol} on {action.ex_date}: missing prior close",
                    details={"instrument_id": instrument_id, "symbol": symbol, "ex_date": action.ex_date.isoformat()},
                )
            frac_cash = quantize_decimal(frac_shares * ref_price, CASH_QUANT)
            frac_basis = quantize_decimal(old_total_basis * frac_shares / exact_new_total, CASH_QUANT)
            self.settled_cash = quantize_decimal(self.settled_cash + frac_cash, CASH_QUANT)
            self.realized_pnl = quantize_decimal(self.realized_pnl + (frac_cash - frac_basis), CASH_QUANT)

        surviving_basis_total = quantize_decimal(old_total_basis - frac_basis, CASH_QUANT)
        fee_attrs = (
            "entry_charges_remaining",
            "entry_slippage_remaining",
            "entry_brokerage_remaining",
            "entry_stt_remaining",
            "entry_exchange_charges_remaining",
            "entry_sebi_fee_remaining",
            "entry_gst_remaining",
            "entry_stamp_duty_remaining",
            "entry_other_charges_remaining",
        )
        old_fee_totals = {
            attr: quantize_decimal(sum((getattr(lot, attr) for lot in lots), Decimal("0.000000")), FEE_QUANT)
            for attr in fee_attrs
        }
        old_orig_qty_total = sum(
            (lot.orig_entry_quantity_remaining for lot in lots), Decimal("0")
        )
        if frac_shares > Decimal("0"):
            surviving_scale = Decimal(new_total_qty) / exact_new_total
            surviving_fee_totals = {
                attr: quantize_decimal(tot * surviving_scale, FEE_QUANT)
                for attr, tot in old_fee_totals.items()
            }
            surviving_orig_qty_total = quantize_decimal(
                old_orig_qty_total * surviving_scale, PRICE_QUANT
            )
        else:
            surviving_fee_totals = old_fee_totals
            surviving_orig_qty_total = old_orig_qty_total

        surviving_pairs = [
            (lot, lot_floors[idx]) for idx, lot in enumerate(lots) if lot_floors[idx] > 0
        ]
        needs_reallocation = frac_shares > Decimal("0") or len(surviving_pairs) < len(lots)

        allocated_basis_running = Decimal("0.00")
        allocated_fees_running = {attr: Decimal("0.000000") for attr in fee_attrs}
        allocated_orig_running = Decimal("0")
        weighted_raw_entry = (
            quantize_decimal(
                sum((lot.raw_entry_price * lot.orig_entry_quantity_remaining for lot in lots), Decimal("0"))
                / old_orig_qty_total,
                PRICE_QUANT,
            )
            if old_orig_qty_total > Decimal("0")
            else lots[0].raw_entry_price
        )
        surviving_lots: list[PositionLot] = []

        for s_idx, (lot, new_q) in enumerate(surviving_pairs):
            lot.cumulative_split_factor = lot.cumulative_split_factor * ratio
            if len(surviving_pairs) < len(lots):
                lot.raw_entry_price = weighted_raw_entry
            lot.split_adjusted_entry_price = quantize_decimal(
                lot.raw_entry_price / lot.cumulative_split_factor, PRICE_QUANT
            )
            if needs_reallocation:
                is_last = s_idx == len(surviving_pairs) - 1
                share_ratio = Decimal(new_q) / Decimal(new_total_qty)
                if is_last:
                    lot.remaining_cost_basis = quantize_decimal(
                        surviving_basis_total - allocated_basis_running, CASH_QUANT
                    )
                    for attr in fee_attrs:
                        setattr(
                            lot,
                            attr,
                            quantize_decimal(surviving_fee_totals[attr] - allocated_fees_running[attr], FEE_QUANT),
                        )
                    lot.orig_entry_quantity_remaining = max(
                        Decimal("0"),
                        surviving_orig_qty_total - allocated_orig_running,
                    )
                else:
                    part_b = quantize_decimal(surviving_basis_total * share_ratio, CASH_QUANT)
                    lot.remaining_cost_basis = part_b
                    allocated_basis_running = quantize_decimal(allocated_basis_running + part_b, CASH_QUANT)
                    for attr in fee_attrs:
                        part_f = quantize_decimal(surviving_fee_totals[attr] * share_ratio, FEE_QUANT)
                        setattr(lot, attr, part_f)
                        allocated_fees_running[attr] = quantize_decimal(
                            allocated_fees_running[attr] + part_f, FEE_QUANT
                        )
                    part_o = quantize_decimal(surviving_orig_qty_total * share_ratio, PRICE_QUANT)
                    lot.orig_entry_quantity_remaining = part_o
                    allocated_orig_running += part_o
            lot.remaining_quantity = new_q
            surviving_lots.append(lot)

        if surviving_lots:
            self.lots_by_instrument[instrument_id] = surviving_lots
        else:
            self.lots_by_instrument.pop(instrument_id, None)

        self.corporate_action_logs.append(
            {
                "instrument_id": instrument_id,
                "symbol": symbol,
                "action_type": action.action_type,
                "ex_date": action.ex_date.isoformat(),
                "ratio": str(ratio.quantize(_FACTOR_Q, rounding=ROUND_HALF_UP)),
                "old_qty": old_total_qty,
                "new_qty": new_total_qty,
                "fractional_shares": str(frac_shares),
                "fractional_cash_inr": str(frac_cash),
                "fractional_basis_inr": str(frac_basis),
            }
        )

    def _resolve_post_split_reference_price(
        self,
        *,
        instrument_id: int,
        ex_date: date,
        trading_date: date,
        ratio: Decimal,
        dataset: HistoricalDataset,
    ) -> Decimal | None:
        bars = dataset.bars_by_instrument.get(instrument_id, {})
        prior_dates = [d for d in bars if d < ex_date]
        if prior_dates:
            prev_close = bars[max(prior_dates)].close
            return quantize_decimal(prev_close / ratio, PRICE_QUANT)
        ex_bar = bars.get(ex_date) or bars.get(trading_date)
        if ex_bar is not None:
            return ex_bar.open
        return None

    def open_buy_lot(
        self,
        *,
        instrument_id: int,
        symbol: str,
        signal_date: date,
        entry_date: date,
        fill_price: Decimal,
        quantity: int,
        costs: CostBreakdown,
        slippage_inr: Decimal,
        signal_score: float,
    ) -> None:
        outflow = abs(costs.net_cash_delta)
        if self.settled_cash < outflow:
            raise ValueError(f"Insufficient settled cash ({self.settled_cash}) for buy outflow ({outflow})")
        self.settled_cash = quantize_decimal(self.settled_cash - outflow, CASH_QUANT)
        self.total_charges = quantize_decimal(self.total_charges + costs.total, FEE_QUANT)
        self.total_slippage = quantize_decimal(self.total_slippage + slippage_inr, FEE_QUANT)
        self.total_gross_turnover = quantize_decimal(
            self.total_gross_turnover + costs.gross_amount, CASH_QUANT
        )

        lot = PositionLot(
            lot_id=self._next_lot_id,
            instrument_id=instrument_id,
            symbol=symbol,
            signal_date=signal_date,
            entry_date=entry_date,
            raw_entry_price=fill_price,
            split_adjusted_entry_price=fill_price,
            entry_quantity=quantity,
            remaining_quantity=quantity,
            orig_entry_quantity_remaining=Decimal(quantity),
            cumulative_split_factor=Decimal("1"),
            remaining_cost_basis=outflow,
            entry_charges_remaining=costs.total,
            entry_slippage_remaining=slippage_inr,
            entry_brokerage_remaining=costs.brokerage,
            entry_stt_remaining=costs.stt,
            entry_exchange_charges_remaining=costs.exchange_charges,
            entry_sebi_fee_remaining=costs.sebi_fee,
            entry_gst_remaining=costs.gst,
            entry_stamp_duty_remaining=costs.stamp_duty,
            entry_other_charges_remaining=costs.other_charges,
            signal_score=signal_score,
        )
        self._next_lot_id += 1
        self.lots_by_instrument.setdefault(instrument_id, []).append(lot)

    def close_sell_fifo(
        self,
        *,
        instrument_id: int,
        symbol: str,
        exit_date: date,
        fill_price: Decimal,
        quantity: int,
        costs: CostBreakdown,
        slippage_inr: Decimal,
        exit_reason: ExitReason,
        settlement_date: date,
    ) -> None:
        lots = self.lots_by_instrument.get(instrument_id, [])
        avail_qty = sum(lot.remaining_quantity for lot in lots)
        if avail_qty < quantity:
            raise ValueError(f"Sell quantity {quantity} exceeds held shares {avail_qty} for {symbol}")

        net_inflow = costs.net_cash_delta
        if net_inflow < Decimal("0"):
            raise ValueError(f"Sell net proceeds became negative ({net_inflow}) after charges")

        if settlement_date <= exit_date:
            self.settled_cash = quantize_decimal(self.settled_cash + net_inflow, CASH_QUANT)
        else:
            self.unsettled_proceeds.append((settlement_date, net_inflow))

        self.total_charges = quantize_decimal(self.total_charges + costs.total, FEE_QUANT)
        self.total_slippage = quantize_decimal(self.total_slippage + slippage_inr, FEE_QUANT)
        self.total_gross_turnover = quantize_decimal(
            self.total_gross_turnover + costs.gross_amount, CASH_QUANT
        )

        # Determine exact FIFO slices first so remainder attribution sums cleanly
        slices: list[tuple[PositionLot, int, bool]] = []
        to_sell = quantity
        for lot in lots:
            if to_sell <= 0:
                break
            take = min(lot.remaining_quantity, to_sell)
            slices.append((lot, take, take == lot.remaining_quantity))
            to_sell -= take

        net_running = Decimal("0.00")
        fee_running = {
            "total": Decimal("0.000000"),
            "slippage": Decimal("0.000000"),
            "brokerage": Decimal("0.000000"),
            "stt": Decimal("0.000000"),
            "exchange": Decimal("0.000000"),
            "sebi": Decimal("0.000000"),
            "gst": Decimal("0.000000"),
            "stamp": Decimal("0.000000"),
            "other": Decimal("0.000000"),
        }

        surviving: list[PositionLot] = []
        taken_ids = {id(lot) for lot, _, _ in slices}

        for idx, (lot, take, full_close) in enumerate(slices):
            is_last = idx == len(slices) - 1
            ratio_q = Decimal(take) / Decimal(quantity)

            if is_last:
                net_slice = quantize_decimal(net_inflow - net_running, CASH_QUANT)
                exit_total = quantize_decimal(costs.total - fee_running["total"], FEE_QUANT)
                exit_slip = quantize_decimal(slippage_inr - fee_running["slippage"], FEE_QUANT)
                exit_brok = quantize_decimal(costs.brokerage - fee_running["brokerage"], FEE_QUANT)
                exit_stt = quantize_decimal(costs.stt - fee_running["stt"], FEE_QUANT)
                exit_exch = quantize_decimal(costs.exchange_charges - fee_running["exchange"], FEE_QUANT)
                exit_sebi = quantize_decimal(costs.sebi_fee - fee_running["sebi"], FEE_QUANT)
                exit_gst = quantize_decimal(costs.gst - fee_running["gst"], FEE_QUANT)
                exit_stamp = quantize_decimal(costs.stamp_duty - fee_running["stamp"], FEE_QUANT)
                exit_other = quantize_decimal(costs.other_charges - fee_running["other"], FEE_QUANT)
            else:
                net_slice = quantize_decimal(net_inflow * ratio_q, CASH_QUANT)
                exit_total = quantize_decimal(costs.total * ratio_q, FEE_QUANT)
                exit_slip = quantize_decimal(slippage_inr * ratio_q, FEE_QUANT)
                exit_brok = quantize_decimal(costs.brokerage * ratio_q, FEE_QUANT)
                exit_stt = quantize_decimal(costs.stt * ratio_q, FEE_QUANT)
                exit_exch = quantize_decimal(costs.exchange_charges * ratio_q, FEE_QUANT)
                exit_sebi = quantize_decimal(costs.sebi_fee * ratio_q, FEE_QUANT)
                exit_gst = quantize_decimal(costs.gst * ratio_q, FEE_QUANT)
                exit_stamp = quantize_decimal(costs.stamp_duty * ratio_q, FEE_QUANT)
                exit_other = quantize_decimal(costs.other_charges * ratio_q, FEE_QUANT)
                net_running = quantize_decimal(net_running + net_slice, CASH_QUANT)
                fee_running["total"] = quantize_decimal(fee_running["total"] + exit_total, FEE_QUANT)
                fee_running["slippage"] = quantize_decimal(fee_running["slippage"] + exit_slip, FEE_QUANT)
                fee_running["brokerage"] = quantize_decimal(fee_running["brokerage"] + exit_brok, FEE_QUANT)
                fee_running["stt"] = quantize_decimal(fee_running["stt"] + exit_stt, FEE_QUANT)
                fee_running["exchange"] = quantize_decimal(fee_running["exchange"] + exit_exch, FEE_QUANT)
                fee_running["sebi"] = quantize_decimal(fee_running["sebi"] + exit_sebi, FEE_QUANT)
                fee_running["gst"] = quantize_decimal(fee_running["gst"] + exit_gst, FEE_QUANT)
                fee_running["stamp"] = quantize_decimal(fee_running["stamp"] + exit_stamp, FEE_QUANT)
                fee_running["other"] = quantize_decimal(fee_running["other"] + exit_other, FEE_QUANT)

            if full_close:
                basis_slice = lot.remaining_cost_basis
                ent_total = lot.entry_charges_remaining
                ent_slip = lot.entry_slippage_remaining
                ent_brok = lot.entry_brokerage_remaining
                ent_stt = lot.entry_stt_remaining
                ent_exch = lot.entry_exchange_charges_remaining
                ent_sebi = lot.entry_sebi_fee_remaining
                ent_gst = lot.entry_gst_remaining
                ent_stamp = lot.entry_stamp_duty_remaining
                ent_other = lot.entry_other_charges_remaining
                orig_slice = lot.orig_entry_quantity_remaining
            else:
                lot_frac = Decimal(take) / Decimal(lot.remaining_quantity)
                basis_slice = quantize_decimal(lot.remaining_cost_basis * lot_frac, CASH_QUANT)
                ent_total = quantize_decimal(lot.entry_charges_remaining * lot_frac, FEE_QUANT)
                ent_slip = quantize_decimal(lot.entry_slippage_remaining * lot_frac, FEE_QUANT)
                ent_brok = quantize_decimal(lot.entry_brokerage_remaining * lot_frac, FEE_QUANT)
                ent_stt = quantize_decimal(lot.entry_stt_remaining * lot_frac, FEE_QUANT)
                ent_exch = quantize_decimal(lot.entry_exchange_charges_remaining * lot_frac, FEE_QUANT)
                ent_sebi = quantize_decimal(lot.entry_sebi_fee_remaining * lot_frac, FEE_QUANT)
                ent_gst = quantize_decimal(lot.entry_gst_remaining * lot_frac, FEE_QUANT)
                ent_stamp = quantize_decimal(lot.entry_stamp_duty_remaining * lot_frac, FEE_QUANT)
                ent_other = quantize_decimal(lot.entry_other_charges_remaining * lot_frac, FEE_QUANT)
                orig_slice = quantize_decimal(lot.orig_entry_quantity_remaining * lot_frac, PRICE_QUANT)

                lot.remaining_quantity -= take
                lot.orig_entry_quantity_remaining = max(
                    Decimal("0"), lot.orig_entry_quantity_remaining - orig_slice
                )
                lot.remaining_cost_basis = quantize_decimal(lot.remaining_cost_basis - basis_slice, CASH_QUANT)
                lot.entry_charges_remaining = quantize_decimal(lot.entry_charges_remaining - ent_total, FEE_QUANT)
                lot.entry_slippage_remaining = quantize_decimal(lot.entry_slippage_remaining - ent_slip, FEE_QUANT)
                lot.entry_brokerage_remaining = quantize_decimal(lot.entry_brokerage_remaining - ent_brok, FEE_QUANT)
                lot.entry_stt_remaining = quantize_decimal(lot.entry_stt_remaining - ent_stt, FEE_QUANT)
                lot.entry_exchange_charges_remaining = quantize_decimal(lot.entry_exchange_charges_remaining - ent_exch, FEE_QUANT)
                lot.entry_sebi_fee_remaining = quantize_decimal(lot.entry_sebi_fee_remaining - ent_sebi, FEE_QUANT)
                lot.entry_gst_remaining = quantize_decimal(lot.entry_gst_remaining - ent_gst, FEE_QUANT)
                lot.entry_stamp_duty_remaining = quantize_decimal(lot.entry_stamp_duty_remaining - ent_stamp, FEE_QUANT)
                lot.entry_other_charges_remaining = quantize_decimal(lot.entry_other_charges_remaining - ent_other, FEE_QUANT)
                surviving.append(lot)

            lot_pnl = quantize_decimal(net_slice - basis_slice, CASH_QUANT)
            self.realized_pnl = quantize_decimal(self.realized_pnl + lot_pnl, CASH_QUANT)
            orig_qty_closed = max(
                1,
                int(orig_slice.to_integral_value(rounding=ROUND_HALF_UP)),
            )

            self.closed_trades.append(
                FIFOTradeRecord(
                    instrument_id=instrument_id,
                    symbol=symbol,
                    side="BUY",
                    signal_date=lot.signal_date,
                    entry_date=lot.entry_date,
                    exit_date=exit_date,
                    raw_entry_price=lot.raw_entry_price,
                    entry_price=lot.split_adjusted_entry_price,
                    exit_price=fill_price,
                    entry_quantity=orig_qty_closed,
                    quantity=take,
                    split_factor=lot.cumulative_split_factor.quantize(_FACTOR_Q, rounding=ROUND_HALF_UP),
                    remaining_cost_basis=basis_slice,
                    pnl=lot_pnl,
                    charges=quantize_decimal(ent_total + exit_total, FEE_QUANT),
                    slippage=quantize_decimal(ent_slip + exit_slip, FEE_QUANT),
                    brokerage=quantize_decimal(ent_brok + exit_brok, FEE_QUANT),
                    stt=quantize_decimal(ent_stt + exit_stt, FEE_QUANT),
                    exchange_charges=quantize_decimal(ent_exch + exit_exch, FEE_QUANT),
                    sebi_fee=quantize_decimal(ent_sebi + exit_sebi, FEE_QUANT),
                    gst=quantize_decimal(ent_gst + exit_gst, FEE_QUANT),
                    stamp_duty=quantize_decimal(ent_stamp + exit_stamp, FEE_QUANT),
                    other_charges=quantize_decimal(ent_other + exit_other, FEE_QUANT),
                    holding_days=(exit_date - lot.entry_date).days,
                    exit_reason=exit_reason.value,
                    signal_score=lot.signal_score,
                )
            )

        for lot in lots:
            if id(lot) not in taken_ids:
                surviving.append(lot)
        if surviving:
            self.lots_by_instrument[instrument_id] = surviving
        else:
            self.lots_by_instrument.pop(instrument_id, None)

    def mark_to_market_invested(
        self,
        market_view: PointInTimeMarketView,
        warnings: list[str],
    ) -> tuple[Decimal, dict[int, Decimal]]:
        """Value all open holdings using causal `t_k` raw close (or last causal close if missing)."""
        invested = Decimal("0.00")
        prices: dict[int, Decimal] = {}
        for iid, lots in sorted(self.lots_by_instrument.items()):
            qty = sum(lot.remaining_quantity for lot in lots)
            if qty <= 0:
                continue
            bar = market_view.get_raw_bar(iid, market_view.as_of_date)
            if bar is not None and not bar.is_suspended:
                px = bar.close
                self._last_known_close[iid] = px
            else:
                latest_bar = market_view.get_latest_raw_bar(iid)
                if iid in self._last_known_close:
                    px = self._last_known_close[iid]
                elif latest_bar is not None:
                    px = latest_bar.close
                    self._last_known_close[iid] = px
                else:
                    px = lots[0].split_adjusted_entry_price
                sym = lots[0].symbol
                msg = (
                    f"STALE_MARK_TO_MARKET: Missing/suspended close for held {sym} on "
                    f"{market_view.as_of_date.isoformat()}; marked at prior causal close {px}"
                )
                if msg not in warnings:
                    warnings.append(msg)
            prices[iid] = px
            invested = quantize_decimal(invested + quantize_decimal(px * Decimal(qty), CASH_QUANT), CASH_QUANT)
        return invested, prices

    def build_all_trade_records(self) -> list[FIFOTradeRecord]:
        """Return closed FIFO trades followed by explicit `OPEN_AT_END` lots."""
        open_records: list[FIFOTradeRecord] = []
        for iid in sorted(self.lots_by_instrument.keys()):
            for lot in self.lots_by_instrument[iid]:
                open_records.append(
                    FIFOTradeRecord(
                        instrument_id=lot.instrument_id,
                        symbol=lot.symbol,
                        side="BUY",
                        signal_date=lot.signal_date,
                        entry_date=lot.entry_date,
                        exit_date=None,
                        raw_entry_price=lot.raw_entry_price,
                        entry_price=lot.split_adjusted_entry_price,
                        exit_price=None,
                        entry_quantity=max(
                            1,
                            int(lot.orig_entry_quantity_remaining.to_integral_value(rounding=ROUND_HALF_UP)),
                        ),
                        quantity=lot.remaining_quantity,
                        split_factor=lot.cumulative_split_factor.quantize(_FACTOR_Q, rounding=ROUND_HALF_UP),
                        remaining_cost_basis=lot.remaining_cost_basis,
                        pnl=None,
                        charges=lot.entry_charges_remaining,
                        slippage=lot.entry_slippage_remaining,
                        brokerage=lot.entry_brokerage_remaining,
                        stt=lot.entry_stt_remaining,
                        exchange_charges=lot.entry_exchange_charges_remaining,
                        sebi_fee=lot.entry_sebi_fee_remaining,
                        gst=lot.entry_gst_remaining,
                        stamp_duty=lot.entry_stamp_duty_remaining,
                        other_charges=lot.entry_other_charges_remaining,
                        holding_days=None,
                        exit_reason=ExitReason.OPEN_AT_END.value,
                        signal_score=lot.signal_score,
                    )
                )
        return list(self.closed_trades) + open_records


class ExecutionSimulator:
    """Executes pending orders at `t_k` open and delisting exits at final session close."""

    def __init__(
        self,
        *,
        config: BacktestConfig,
        cost_schedule: CostSchedule,
        slippage_model: SlippageModel,
        risk_engine: RiskEngine | None,
    ) -> None:
        self.config = config
        self.cost_schedule = cost_schedule
        self.slippage_model = slippage_model
        self.risk_engine = risk_engine

    def execute_open_orders(
        self,
        *,
        session_idx: int,
        sessions: list[date],
        pending_orders: list[PendingOrder],
        ledger: PortfolioLedger,
        market_view: PointInTimeMarketView,
        current_drawdown: float,
    ) -> tuple[Decimal, Decimal, Decimal]:
        """Execute queued `t_{k-1}` orders at `t_k` open (`SELL` before `BUY`).

        Returns `(turnover_inr, charges_inr, slippage_inr)` for session `t_k`.
        """
        trading_date = sessions[session_idx]
        sells = [o for o in pending_orders if o.side == "SELL"]
        buys = sorted(
            [o for o in pending_orders if o.side == "BUY"],
            key=lambda o: (-float(o.signal_score), o.instrument_id),
        )

        day_turnover = Decimal("0.00")
        day_charges = Decimal("0.000000")
        day_slippage = Decimal("0.000000")

        # 1) Execute SELLs first
        for order in sells:
            bar = market_view.get_raw_bar(order.instrument_id, trading_date)
            held_qty = ledger.held_quantity(order.instrument_id)
            qty = held_qty if order.close_position else order.quantity
            if held_qty <= 0 or qty <= 0:
                ledger.order_events.append(
                    OrderEvent(
                        trading_date=trading_date,
                        signal_date=order.signal_date,
                        instrument_id=order.instrument_id,
                        symbol=order.symbol,
                        side="SELL",
                        requested_quantity=order.quantity,
                        filled_quantity=0,
                        status="REJECTED",
                        reason_code=OrderRejectReason.NO_POSITION.value,
                        detail="No open shares available to sell",
                    )
                )
                continue
            if qty > held_qty:
                ledger.order_events.append(
                    OrderEvent(
                        trading_date=trading_date,
                        signal_date=order.signal_date,
                        instrument_id=order.instrument_id,
                        symbol=order.symbol,
                        side="SELL",
                        requested_quantity=qty,
                        filled_quantity=0,
                        status="REJECTED",
                        reason_code=OrderRejectReason.NO_POSITION.value,
                        detail=f"Requested sell qty {qty} exceeds holding {held_qty}; short selling disabled",
                    )
                )
                continue

            reject_reason, reject_detail = self._check_common_open_gates(
                order=order, qty=qty, bar=bar, market_view=market_view
            )
            if reject_reason is not None:
                ledger.order_events.append(
                    OrderEvent(
                        trading_date=trading_date,
                        signal_date=order.signal_date,
                        instrument_id=order.instrument_id,
                        symbol=order.symbol,
                        side="SELL",
                        requested_quantity=qty,
                        filled_quantity=0,
                        status="REJECTED",
                        reason_code=reject_reason.value,
                        detail=reject_detail,
                    )
                )
                continue
            assert bar is not None

            if bar.lower_circuit is not None and bar.open <= bar.lower_circuit:
                ledger.order_events.append(
                    OrderEvent(
                        trading_date=trading_date,
                        signal_date=order.signal_date,
                        instrument_id=order.instrument_id,
                        symbol=order.symbol,
                        side="SELL",
                        requested_quantity=qty,
                        filled_quantity=0,
                        status="REJECTED",
                        reason_code=OrderRejectReason.CIRCUIT_LOCKED.value,
                        detail=f"Open {bar.open} <= lower_circuit {bar.lower_circuit}",
                    )
                )
                continue

            fill_p, slip_inr = self.slippage_model.compute_fill_price(
                "SELL",
                bar.open,
                qty,
                causal_adv_20=order.causal_adv_20,
                lower_circuit=bar.lower_circuit,
                upper_circuit=bar.upper_circuit,
            )
            costs = self.cost_schedule.compute_charges("SELL", fill_p, qty)
            if costs.net_cash_delta < Decimal("0"):
                ledger.order_events.append(
                    OrderEvent(
                        trading_date=trading_date,
                        signal_date=order.signal_date,
                        instrument_id=order.instrument_id,
                        symbol=order.symbol,
                        side="SELL",
                        requested_quantity=qty,
                        filled_quantity=0,
                        status="REJECTED",
                        reason_code=OrderRejectReason.INVALID_PRICE.value,
                        detail="Sell net proceeds negative after charges",
                    )
                )
                continue

            settle_d = _advance_trading_days(session_idx, self.config.settlement_lag_days, sessions)
            ledger.close_sell_fifo(
                instrument_id=order.instrument_id,
                symbol=order.symbol,
                exit_date=trading_date,
                fill_price=fill_p,
                quantity=qty,
                costs=costs,
                slippage_inr=slip_inr,
                exit_reason=order.exit_reason,
                settlement_date=settle_d,
            )
            day_turnover = quantize_decimal(day_turnover + costs.gross_amount, CASH_QUANT)
            day_charges = quantize_decimal(day_charges + costs.total, FEE_QUANT)
            day_slippage = quantize_decimal(day_slippage + slip_inr, FEE_QUANT)
            ledger.order_events.append(
                OrderEvent(
                    trading_date=trading_date,
                    signal_date=order.signal_date,
                    instrument_id=order.instrument_id,
                    symbol=order.symbol,
                    side="SELL",
                    requested_quantity=qty,
                    filled_quantity=qty,
                    status="FILLED",
                    detail=order.reason,
                    order_price=bar.open,
                    fill_price=fill_p,
                    total_charges=costs.total,
                    slippage_inr=slip_inr,
                )
            )

        # 2) Execute BUYs strictly against settled_cash (never unsettled SELL proceeds when lag >= 1)
        for order in buys:
            bar = market_view.get_raw_bar(order.instrument_id, trading_date)
            qty = order.quantity
            reject_reason, reject_detail = self._check_common_open_gates(
                order=order, qty=qty, bar=bar, market_view=market_view
            )
            if reject_reason is not None:
                ledger.order_events.append(
                    OrderEvent(
                        trading_date=trading_date,
                        signal_date=order.signal_date,
                        instrument_id=order.instrument_id,
                        symbol=order.symbol,
                        side="BUY",
                        requested_quantity=qty,
                        filled_quantity=0,
                        status="REJECTED",
                        reason_code=reject_reason.value,
                        detail=reject_detail,
                    )
                )
                continue
            assert bar is not None

            if bar.upper_circuit is not None and bar.open >= bar.upper_circuit:
                ledger.order_events.append(
                    OrderEvent(
                        trading_date=trading_date,
                        signal_date=order.signal_date,
                        instrument_id=order.instrument_id,
                        symbol=order.symbol,
                        side="BUY",
                        requested_quantity=qty,
                        filled_quantity=0,
                        status="REJECTED",
                        reason_code=OrderRejectReason.CIRCUIT_LOCKED.value,
                        detail=f"Open {bar.open} >= upper_circuit {bar.upper_circuit}",
                    )
                )
                continue

            fill_p, slip_inr = self.slippage_model.compute_fill_price(
                "BUY",
                bar.open,
                qty,
                causal_adv_20=order.causal_adv_20,
                lower_circuit=bar.lower_circuit,
                upper_circuit=bar.upper_circuit,
            )
            costs = self.cost_schedule.compute_charges("BUY", fill_p, qty)
            required_cash = abs(costs.net_cash_delta)

            if ledger.settled_cash < required_cash:
                ledger.order_events.append(
                    OrderEvent(
                        trading_date=trading_date,
                        signal_date=order.signal_date,
                        instrument_id=order.instrument_id,
                        symbol=order.symbol,
                        side="BUY",
                        requested_quantity=qty,
                        filled_quantity=0,
                        status="REJECTED",
                        reason_code=OrderRejectReason.INSUFFICIENT_CASH.value,
                        detail=(
                            f"Need settled INR {required_cash}, available settled INR {ledger.settled_cash} "
                            f"(unsettled INR {ledger.unsettled_cash})"
                        ),
                    )
                )
                continue

            if self.config.enforce_risk_gates and self.risk_engine is not None:
                gate_err = self._validate_buy_risk_gates(
                    order=order,
                    qty=qty,
                    fill_price=fill_p,
                    required_cash=required_cash,
                    trading_date=trading_date,
                    ledger=ledger,
                    market_view=market_view,
                    current_drawdown=current_drawdown,
                )
                if gate_err is not None:
                    reason_code, detail = gate_err
                    ledger.order_events.append(
                        OrderEvent(
                            trading_date=trading_date,
                            signal_date=order.signal_date,
                            instrument_id=order.instrument_id,
                            symbol=order.symbol,
                            side="BUY",
                            requested_quantity=qty,
                            filled_quantity=0,
                            status="REJECTED",
                            reason_code=reason_code.value,
                            detail=detail,
                        )
                    )
                    continue

            ledger.open_buy_lot(
                instrument_id=order.instrument_id,
                symbol=order.symbol,
                signal_date=order.signal_date,
                entry_date=trading_date,
                fill_price=fill_p,
                quantity=qty,
                costs=costs,
                slippage_inr=slip_inr,
                signal_score=order.signal_score,
            )
            day_turnover = quantize_decimal(day_turnover + costs.gross_amount, CASH_QUANT)
            day_charges = quantize_decimal(day_charges + costs.total, FEE_QUANT)
            day_slippage = quantize_decimal(day_slippage + slip_inr, FEE_QUANT)
            ledger.order_events.append(
                OrderEvent(
                    trading_date=trading_date,
                    signal_date=order.signal_date,
                    instrument_id=order.instrument_id,
                    symbol=order.symbol,
                    side="BUY",
                    requested_quantity=qty,
                    filled_quantity=qty,
                    status="FILLED",
                    detail=order.reason,
                    order_price=bar.open,
                    fill_price=fill_p,
                    total_charges=costs.total,
                    slippage_inr=slip_inr,
                )
            )

        return day_turnover, day_charges, day_slippage

    def _check_common_open_gates(
        self,
        *,
        order: PendingOrder,
        qty: int,
        bar: PriceBar | None,
        market_view: PointInTimeMarketView,
    ) -> tuple[OrderRejectReason | None, str]:
        eligible_ok = (
            market_view.is_eligible(order.instrument_id)
            if order.side == "BUY"
            else market_view.is_tradable_on_exchange(order.instrument_id)
        )
        if not eligible_ok:
            return OrderRejectReason.NOT_ELIGIBLE, "Instrument not eligible on execution date"
        if bar is None:
            return OrderRejectReason.MISSING_BAR, f"Missing OHLCV bar on {market_view.as_of_date}"
        if bar.is_suspended:
            return OrderRejectReason.SUSPENDED, f"Instrument suspended on {market_view.as_of_date}"
        if bar.volume <= 0:
            return OrderRejectReason.ZERO_VOLUME, f"Zero traded volume on {market_view.as_of_date}"
        if bar.open <= Decimal("0"):
            return OrderRejectReason.INVALID_PRICE, f"Non-positive open price {bar.open}"

        min_adv_required = (
            self.config.min_adv_shares
            if self.config.min_adv_shares is not None and self.config.min_adv_shares > 0
            else None
        )
        needs_adv = (
            self.config.max_participation_rate is not None
            or self.config.slippage_config.model == "volume_impact"
            or (order.side == "BUY" and min_adv_required is not None)
        )
        if needs_adv:
            if order.causal_adv_20 is None or order.causal_adv_20 <= Decimal("0"):
                return (
                    OrderRejectReason.INSUFFICIENT_ADV,
                    "Causal trailing 20-session ADV unavailable for participation/slippage gate",
                )
            if order.side == "BUY" and min_adv_required is not None and order.causal_adv_20 < Decimal(min_adv_required):
                return (
                    OrderRejectReason.INSUFFICIENT_ADV,
                    f"Causal ADV_20 ({order.causal_adv_20}) below min_adv_shares ({min_adv_required})",
                )
            if self.config.max_participation_rate is not None:
                max_shares = order.causal_adv_20 * self.config.max_participation_rate
                if Decimal(qty) > max_shares:
                    return (
                        OrderRejectReason.PARTICIPATION_CAP,
                        f"Order qty {qty} exceeds {self.config.max_participation_rate * 100:.1f}% of causal ADV_20 ({order.causal_adv_20})",
                    )
        return None, ""

    def _validate_buy_risk_gates(
        self,
        *,
        order: PendingOrder,
        qty: int,
        fill_price: Decimal,
        required_cash: Decimal,
        trading_date: date,
        ledger: PortfolioLedger,
        market_view: PointInTimeMarketView,
        current_drawdown: float,
    ) -> tuple[OrderRejectReason, str] | None:
        assert self.risk_engine is not None
        target_meta = market_view.get_instrument_meta(order.instrument_id)
        target_sector = (target_meta.sector or "").strip() if target_meta else ""

        invested_val = Decimal("0.00")
        existing_stock_val = Decimal("0.00")
        existing_sector_val = Decimal("0.00")

        for iid, lots in ledger.lots_by_instrument.items():
            h_qty = sum(lot.remaining_quantity for lot in lots)
            if h_qty <= 0:
                continue
            cur_bar = market_view.get_raw_bar(iid, trading_date)
            if iid == order.instrument_id and cur_bar is not None:
                mark_px = cur_bar.open
            elif cur_bar is not None and not cur_bar.is_suspended:
                mark_px = cur_bar.open
            else:
                latest_b = market_view.get_latest_raw_bar(iid)
                mark_px = latest_b.close if latest_b is not None else lots[0].split_adjusted_entry_price
            pos_val = quantize_decimal(mark_px * Decimal(h_qty), CASH_QUANT)
            invested_val = quantize_decimal(invested_val + pos_val, CASH_QUANT)
            if iid == order.instrument_id:
                existing_stock_val = quantize_decimal(existing_stock_val + pos_val, CASH_QUANT)
            h_meta = market_view.get_instrument_meta(iid)
            h_sector = (h_meta.sector or "").strip() if h_meta else ""
            if target_sector and h_sector == target_sector:
                existing_sector_val = quantize_decimal(existing_sector_val + pos_val, CASH_QUANT)

        portfolio_val = quantize_decimal(
            ledger.total_cash_balance + ledger.total_dividend_receivable + invested_val,
            CASH_QUANT,
        )

        # Gate 2: data age prior to open (<= 2 trading sessions up to t_{k-1})
        prior_dates = [d for d in market_view._sessions_up_to_date if d < trading_date]
        data_age = order.data_age_days
        if prior_dates:
            latest_before_open = None
            bars = market_view._dataset.bars_by_instrument.get(order.instrument_id, {})
            prior_bar_dates = [d for d in bars if d <= prior_dates[-1]]
            if prior_bar_dates:
                latest_before_open = max(prior_bar_dates)
            if latest_before_open is not None and latest_before_open in market_view._session_idx_map:
                data_age = max(0, (len(prior_dates) - 1) - market_view._session_idx_map[latest_before_open])

        res = self.risk_engine.validate_trade(
            portfolio_value=float(portfolio_val),
            cash_balance=float(ledger.settled_cash),
            entry_price=float(fill_price),
            stop_loss=float(order.stop_loss) if order.stop_loss is not None else None,
            quantity=qty,
            sector=target_sector,
            current_sector_exposure=float(existing_sector_val),
            current_stock_allocation=float(existing_stock_val),
            current_drawdown=current_drawdown,
            data_age_days=data_age,
            is_suspended=False,
            avg_daily_volume=float(order.causal_adv_20) if order.causal_adv_20 is not None else None,
        )
        rejections = list(res.rejections)
        min_reserve = quantize_decimal(
            portfolio_val * Decimal(str(self.risk_engine.min_cash_reserve)),
            CASH_QUANT,
        )
        cash_after = quantize_decimal(ledger.settled_cash - required_cash, CASH_QUANT)
        if cash_after < min_reserve:
            rejections.append(
                f"Settled cash after buy/costs (INR {cash_after}) breaches minimum reserve INR {min_reserve}"
            )
            return OrderRejectReason.RISK_GATE_REJECTED, "; ".join(dict.fromkeys(rejections))
        if not res.passed:
            return OrderRejectReason.RISK_GATE_REJECTED, "; ".join(dict.fromkeys(rejections))
        return None

    def force_delisting_exits_at_close(
        self,
        *,
        session_idx: int,
        sessions: list[date],
        ledger: PortfolioLedger,
        market_view: PointInTimeMarketView,
        pending_orders: list[PendingOrder],
    ) -> tuple[list[PendingOrder], Decimal, Decimal, Decimal]:
        """Force-exit holdings on their final eligible trading session at close, or fail closed."""
        trading_date = sessions[session_idx]
        next_session = sessions[session_idx + 1] if session_idx + 1 < len(sessions) else None

        day_turnover = Decimal("0.00")
        day_charges = Decimal("0.000000")
        day_slippage = Decimal("0.000000")
        remaining_orders = list(pending_orders)

        for iid in sorted(list(ledger.lots_by_instrument.keys())):
            meta = market_view.get_instrument_meta(iid)
            if meta is None or meta.delisted_date is None:
                continue
            is_final_session = (
                meta.delisted_date <= self.config.end_date
                and (
                    trading_date >= meta.delisted_date
                    or next_session is None
                    or next_session > meta.delisted_date
                )
            )
            if not is_final_session:
                continue

            # Cancel any queued orders for this delisting instrument
            filtered_orders: list[PendingOrder] = []
            for ord_item in remaining_orders:
                if ord_item.instrument_id == iid:
                    ledger.order_events.append(
                        OrderEvent(
                            trading_date=trading_date,
                            signal_date=ord_item.signal_date,
                            instrument_id=iid,
                            symbol=ord_item.symbol,
                            side=ord_item.side,
                            requested_quantity=ord_item.quantity,
                            filled_quantity=0,
                            status="CANCELLED",
                            reason_code=OrderRejectReason.NOT_ELIGIBLE.value,
                            detail=f"Instrument delisted on {meta.delisted_date}",
                        )
                    )
                else:
                    filtered_orders.append(ord_item)
            remaining_orders = filtered_orders

            qty = ledger.held_quantity(iid)
            if qty <= 0:
                continue

            bar = market_view.get_raw_bar(iid, trading_date)
            if (
                bar is None
                or bar.is_suspended
                or bar.volume <= 0
                or bar.close <= Decimal("0")
                or (bar.lower_circuit is not None and bar.close <= bar.lower_circuit)
            ):
                raise UnresolvedBacktestError(
                    f"Unresolved delisting for held {meta.symbol} (instrument_id={iid}) on {trading_date}: "
                    "missing/suspended/illiquid/circuit-locked final close; refusing to fabricate recovery value",
                    details={
                        "reason": "UNRESOLVED_DELISTING",
                        "instrument_id": iid,
                        "symbol": meta.symbol,
                        "delisted_date": meta.delisted_date.isoformat(),
                        "session_date": trading_date.isoformat(),
                    },
                )

            causal_adv = market_view.get_causal_adv_20(iid)
            if self.config.slippage_config.model == "volume_impact" and (
                causal_adv is None or causal_adv <= Decimal("0")
            ):
                raise UnresolvedBacktestError(
                    f"Unresolved delisting for held {meta.symbol} on {trading_date}: missing causal ADV_20 for volume_impact slippage",
                    details={
                        "reason": "UNRESOLVED_DELISTING",
                        "instrument_id": iid,
                        "symbol": meta.symbol,
                        "delisted_date": meta.delisted_date.isoformat(),
                        "session_date": trading_date.isoformat(),
                    },
                )

            fill_p, slip_inr = self.slippage_model.compute_fill_price(
                "SELL",
                bar.close,
                qty,
                causal_adv_20=causal_adv,
                lower_circuit=bar.lower_circuit,
                upper_circuit=bar.upper_circuit,
            )
            costs = self.cost_schedule.compute_charges("SELL", fill_p, qty)
            if costs.net_cash_delta < Decimal("0"):
                raise UnresolvedBacktestError(
                    f"Delisting exit proceeds became negative for {meta.symbol} on {trading_date}",
                    details={"reason": "UNRESOLVED_DELISTING", "instrument_id": iid, "symbol": meta.symbol},
                )

            settle_d = _advance_trading_days(session_idx, self.config.settlement_lag_days, sessions)
            ledger.close_sell_fifo(
                instrument_id=iid,
                symbol=meta.symbol,
                exit_date=trading_date,
                fill_price=fill_p,
                quantity=qty,
                costs=costs,
                slippage_inr=slip_inr,
                exit_reason=ExitReason.FORCED_DELISTING,
                settlement_date=settle_d,
            )
            day_turnover = quantize_decimal(day_turnover + costs.gross_amount, CASH_QUANT)
            day_charges = quantize_decimal(day_charges + costs.total, FEE_QUANT)
            day_slippage = quantize_decimal(day_slippage + slip_inr, FEE_QUANT)
            ledger.order_events.append(
                OrderEvent(
                    trading_date=trading_date,
                    signal_date=trading_date,
                    instrument_id=iid,
                    symbol=meta.symbol,
                    side="SELL",
                    requested_quantity=qty,
                    filled_quantity=qty,
                    status="FILLED",
                    detail=f"Forced delisting exit on final eligible session (delisted_date={meta.delisted_date})",
                    order_price=bar.close,
                    fill_price=fill_p,
                    total_charges=costs.total,
                    slippage_inr=slip_inr,
                )
            )

        return remaining_orders, day_turnover, day_charges, day_slippage
