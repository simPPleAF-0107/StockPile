"""
ArthNex AI — Portfolio Manager

Portfolio accounting, position sizing, and optimization
for Indian equity markets with ₹5,000 capital constraints.
"""
from __future__ import annotations

import logging
import math
import numbers
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

import numpy as np

logger = logging.getLogger(__name__)

# Canonical quantization policy (explicit ROUND_HALF_UP across all paper-trading paths)
FEE_QUANT = Decimal("0.000001")    # 6 decimal places for statutory charges (Numeric(14, 6))
PRICE_QUANT = Decimal("0.0001")    # 4 decimal places for fill prices (Numeric(16, 4))
CASH_QUANT = Decimal("0.01")       # 2 decimal places / paise for cash & net settlement (Numeric(20, 2))


def quantize_decimal(value: Decimal | int | float | str, quant: Decimal) -> Decimal:
    """Quantize a monetary/fee scalar deterministically using ROUND_HALF_UP."""
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"Non-finite monetary value: {value!r}")
    return dec.quantize(quant, rounding=ROUND_HALF_UP)


# ═══════════════════════════════════════════════════════════════════
# Indian Trading Cost Model
# ═══════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class DecimalTradingCharges:
    """Six-decimal statutory charge breakdown for Indian equity delivery trades."""

    brokerage: Decimal
    stt: Decimal
    exchange_charges: Decimal
    sebi_fee: Decimal
    gst: Decimal
    stamp_duty: Decimal
    total: Decimal

    def as_dict(self) -> dict[str, float]:
        return {
            "brokerage": float(self.brokerage),
            "stt": float(self.stt),
            "exchange_charges": float(self.exchange_charges),
            "sebi_fee": float(self.sebi_fee),
            "gst": float(self.gst),
            "stamp_duty": float(self.stamp_duty),
            "total": float(self.total),
        }

    def as_str_dict(self) -> dict[str, str]:
        return {
            "brokerage": str(self.brokerage),
            "stt": str(self.stt),
            "exchange_charges": str(self.exchange_charges),
            "sebi_fee": str(self.sebi_fee),
            "gst": str(self.gst),
            "stamp_duty": str(self.stamp_duty),
            "total": str(self.total),
        }


@dataclass(frozen=True)
class DecimalOrderExecution:
    """Exact Decimal execution record returned by `PaperBroker`."""

    symbol: str
    side: str
    quantity: int
    order_price: Decimal
    fill_price: Decimal
    gross_amount: Decimal
    charges: DecimalTradingCharges
    net_amount: Decimal
    status: str = "FILLED"

@dataclass
class TradingCharges:
    """Breakdown of Indian equity trading charges."""
    brokerage: float = 0.0
    stt: float = 0.0
    exchange_charges: float = 0.0
    sebi_fee: float = 0.0
    gst: float = 0.0
    stamp_duty: float = 0.0
    total: float = 0.0

    def as_dict(self) -> dict:
        return {
            "brokerage": round(self.brokerage, 4),
            "stt": round(self.stt, 4),
            "exchange_charges": round(self.exchange_charges, 4),
            "sebi_fee": round(self.sebi_fee, 6),
            "gst": round(self.gst, 4),
            "stamp_duty": round(self.stamp_duty, 4),
            "total": round(self.total, 4),
        }


class IndianTradingCosts:
    """Compute all applicable charges for Indian equity delivery trades.

    Supports Zerodha/Groww-style flat brokerage and percentage-based models.
    """

    def __init__(
        self,
        flat_brokerage: float = 20.0,  # ₹20 per order (Zerodha delivery = ₹0)
        brokerage_pct: float = 0.0,  # or percentage
        stt_delivery_sell_pct: float = 0.001,  # 0.1% on sell side
        exchange_charges_pct: float = 0.0000345,  # 0.00345%
        sebi_fee_pct: float = 0.000001,  # 0.0001%
        gst_pct: float = 0.18,  # 18% on brokerage + exchange + SEBI
        stamp_duty_buy_pct: float = 0.00015,  # 0.015% on buy side
    ):
        self.flat_brokerage = flat_brokerage
        self.brokerage_pct = brokerage_pct
        self.stt_delivery_sell_pct = stt_delivery_sell_pct
        self.exchange_charges_pct = exchange_charges_pct
        self.sebi_fee_pct = sebi_fee_pct
        self.gst_pct = gst_pct
        self.stamp_duty_buy_pct = stamp_duty_buy_pct

    def compute_buy_decimal(self, price: Decimal | float | int | str, quantity: int) -> DecimalTradingCharges:
        """Compute 6-decimal BUY delivery charges with explicit ROUND_HALF_UP."""
        if isinstance(quantity, bool) or not isinstance(quantity, numbers.Integral) or int(quantity) < 0:
            raise ValueError(f"Invalid quantity: {quantity!r}")
        p = price if isinstance(price, Decimal) else Decimal(str(price))
        if not p.is_finite() or p < 0:
            raise ValueError(f"Invalid price: {price!r}")
        turnover = p * Decimal(int(quantity))
        brokerage = quantize_decimal(
            max(Decimal(str(self.flat_brokerage)), turnover * Decimal(str(self.brokerage_pct))),
            FEE_QUANT,
        )
        stt = Decimal("0.000000")
        exchange_charges = quantize_decimal(turnover * Decimal(str(self.exchange_charges_pct)), FEE_QUANT)
        sebi_fee = quantize_decimal(turnover * Decimal(str(self.sebi_fee_pct)), FEE_QUANT)
        gst = quantize_decimal(
            (brokerage + exchange_charges + sebi_fee) * Decimal(str(self.gst_pct)),
            FEE_QUANT,
        )
        stamp_duty = quantize_decimal(turnover * Decimal(str(self.stamp_duty_buy_pct)), FEE_QUANT)
        total = quantize_decimal(
            brokerage + stt + exchange_charges + sebi_fee + gst + stamp_duty,
            FEE_QUANT,
        )
        return DecimalTradingCharges(
            brokerage=brokerage,
            stt=stt,
            exchange_charges=exchange_charges,
            sebi_fee=sebi_fee,
            gst=gst,
            stamp_duty=stamp_duty,
            total=total,
        )

    def compute_sell_decimal(self, price: Decimal | float | int | str, quantity: int) -> DecimalTradingCharges:
        """Compute 6-decimal SELL delivery charges with explicit ROUND_HALF_UP."""
        if isinstance(quantity, bool) or not isinstance(quantity, numbers.Integral) or int(quantity) < 0:
            raise ValueError(f"Invalid quantity: {quantity!r}")
        p = price if isinstance(price, Decimal) else Decimal(str(price))
        if not p.is_finite() or p < 0:
            raise ValueError(f"Invalid price: {price!r}")
        turnover = p * Decimal(int(quantity))
        brokerage = quantize_decimal(
            max(Decimal(str(self.flat_brokerage)), turnover * Decimal(str(self.brokerage_pct))),
            FEE_QUANT,
        )
        stt = quantize_decimal(turnover * Decimal(str(self.stt_delivery_sell_pct)), FEE_QUANT)
        exchange_charges = quantize_decimal(turnover * Decimal(str(self.exchange_charges_pct)), FEE_QUANT)
        sebi_fee = quantize_decimal(turnover * Decimal(str(self.sebi_fee_pct)), FEE_QUANT)
        gst = quantize_decimal(
            (brokerage + exchange_charges + sebi_fee) * Decimal(str(self.gst_pct)),
            FEE_QUANT,
        )
        stamp_duty = Decimal("0.000000")
        total = quantize_decimal(
            brokerage + stt + exchange_charges + sebi_fee + gst + stamp_duty,
            FEE_QUANT,
        )
        return DecimalTradingCharges(
            brokerage=brokerage,
            stt=stt,
            exchange_charges=exchange_charges,
            sebi_fee=sebi_fee,
            gst=gst,
            stamp_duty=stamp_duty,
            total=total,
        )

    def compute_buy(self, price: float, quantity: int) -> TradingCharges:
        """Compute charges for a BUY delivery order."""
        dec = self.compute_buy_decimal(price, quantity)
        return TradingCharges(
            brokerage=float(dec.brokerage),
            stt=float(dec.stt),
            exchange_charges=float(dec.exchange_charges),
            sebi_fee=float(dec.sebi_fee),
            gst=float(dec.gst),
            stamp_duty=float(dec.stamp_duty),
            total=float(dec.total),
        )

    def compute_sell(self, price: float, quantity: int) -> TradingCharges:
        """Compute charges for a SELL delivery order."""
        dec = self.compute_sell_decimal(price, quantity)
        return TradingCharges(
            brokerage=float(dec.brokerage),
            stt=float(dec.stt),
            exchange_charges=float(dec.exchange_charges),
            sebi_fee=float(dec.sebi_fee),
            gst=float(dec.gst),
            stamp_duty=float(dec.stamp_duty),
            total=float(dec.total),
        )

    def round_trip_cost(self, price: float, quantity: int) -> float:
        """Total round-trip (buy + sell) cost estimate."""
        buy = self.compute_buy(price, quantity)
        sell = self.compute_sell(price, quantity)
        return buy.total + sell.total

    def round_trip_pct(self, price: float, quantity: int) -> float:
        """Round-trip cost as percentage of turnover."""
        turnover = price * quantity * 2  # buy + sell
        cost = self.round_trip_cost(price, quantity)
        return cost / turnover if turnover > 0 else 0


# ═══════════════════════════════════════════════════════════════════
# Position Sizing
# ═══════════════════════════════════════════════════════════════════


class PositionSizer:
    """Calculate optimal position sizes respecting risk and capital constraints.

    Implements multiple sizing methods and applies allocation caps.
    With ₹5,000 capital, positions must be carefully sized.
    """

    def __init__(
        self,
        max_risk_per_position_pct: float = 0.5,
        max_single_stock_pct: float = 20.0,
        min_position_value: float = 500.0,
    ):
        self.max_risk_pct = max_risk_per_position_pct / 100
        self.max_stock_pct = max_single_stock_pct / 100
        self.min_position_value = min_position_value

    def fixed_fractional(
        self,
        capital: float,
        entry_price: float,
        stop_loss: float,
        cash_available: float,
    ) -> dict:
        """Fixed fractional risk model.

        quantity = risk_budget / (entry - stop)
        Subject to: allocation cap, cash cap
        """
        if entry_price <= 0 or stop_loss <= 0:
            return self._reject("Invalid prices")

        risk_per_share = abs(entry_price - stop_loss)
        if risk_per_share == 0:
            return self._reject("Stop loss equals entry price")

        # Risk budget
        risk_budget = capital * self.max_risk_pct
        qty_risk = math.floor(risk_budget / risk_per_share)

        # Allocation cap
        max_value = capital * self.max_stock_pct
        qty_alloc = math.floor(max_value / entry_price) if entry_price > 0 else 0

        # Cash cap
        qty_cash = math.floor(cash_available / entry_price) if entry_price > 0 else 0

        # Final quantity
        quantity = min(qty_risk, qty_alloc, qty_cash)

        # Minimum position check
        if quantity <= 0:
            return self._reject("Quantity rounds to zero")

        position_value = entry_price * quantity
        if position_value < self.min_position_value:
            return self._reject(
                f"Position value ₹{position_value:.0f} below minimum ₹{self.min_position_value:.0f}"
            )

        return {
            "approved": True,
            "quantity": quantity,
            "position_value": round(position_value, 2),
            "risk_amount": round(risk_per_share * quantity, 2),
            "risk_pct": round(risk_per_share * quantity / capital * 100, 2),
            "allocation_pct": round(position_value / capital * 100, 2),
            "sizing_method": "fixed_fractional",
            "limits_applied": {
                "risk_qty": qty_risk,
                "allocation_qty": qty_alloc,
                "cash_qty": qty_cash,
                "binding_constraint": (
                    "risk" if quantity == qty_risk else
                    "allocation" if quantity == qty_alloc else
                    "cash"
                ),
            },
        }

    def volatility_based(
        self,
        capital: float,
        entry_price: float,
        atr: float,
        cash_available: float,
        risk_target: float = 0.005,  # 0.5% portfolio risk
        atr_multiplier: float = 2.0,
    ) -> dict:
        """Size position based on ATR (volatility).

        position_value = capital × risk_target / (atr_ratio × multiplier)
        """
        if atr <= 0 or entry_price <= 0:
            return self._reject("Invalid ATR or price")

        atr_ratio = atr / entry_price
        target_value = capital * risk_target / (atr_ratio * atr_multiplier)

        qty = math.floor(target_value / entry_price)
        max_value = capital * self.max_stock_pct
        qty_alloc = math.floor(max_value / entry_price)
        qty_cash = math.floor(cash_available / entry_price)

        quantity = min(qty, qty_alloc, qty_cash)

        if quantity <= 0:
            return self._reject("Quantity rounds to zero")

        position_value = entry_price * quantity
        if position_value < self.min_position_value:
            return self._reject(
                f"Position value ₹{position_value:.0f} below minimum"
            )

        return {
            "approved": True,
            "quantity": quantity,
            "position_value": round(position_value, 2),
            "allocation_pct": round(position_value / capital * 100, 2),
            "sizing_method": "volatility_based",
            "atr_used": round(atr, 2),
        }

    @staticmethod
    def _reject(reason: str) -> dict:
        return {
            "approved": False,
            "quantity": 0,
            "reason": reason,
        }


# ═══════════════════════════════════════════════════════════════════
# Paper Broker
# ═══════════════════════════════════════════════════════════════════


class PaperBroker:
    """Simulated broker for paper trading.

    Executes at next-open price with configurable slippage.
    Tracks all charges separately using IndianTradingCosts.
    """

    def __init__(
        self,
        slippage_pct: float = 0.0005,  # 0.05% default slippage
        cost_model: IndianTradingCosts | None = None,
    ):
        self.slippage_pct = slippage_pct
        self.costs = cost_model or IndianTradingCosts(flat_brokerage=0)
        self._orders: list[dict] = []

    def _validate_order_inputs(
        self, quantity: int, market_price: Decimal | float | int | str
    ) -> tuple[int, Decimal]:
        if isinstance(quantity, bool) or not isinstance(quantity, numbers.Integral) or int(quantity) <= 0:
            raise ValueError(f"Whole-share positive integer quantity required, got {quantity!r}")
        raw_price = market_price if isinstance(market_price, Decimal) else Decimal(str(market_price))
        if not raw_price.is_finite() or raw_price <= 0:
            raise ValueError(f"Positive finite market price required, got {market_price!r}")
        return int(quantity), quantize_decimal(raw_price, PRICE_QUANT)

    def execute_buy_decimal(
        self,
        symbol: str,
        quantity: int,
        market_price: Decimal | float | int | str,
    ) -> DecimalOrderExecution:
        """Simulate a BUY order in Decimal arithmetic at fill price + slippage."""
        qty, order_p = self._validate_order_inputs(quantity, market_price)
        fill_p = quantize_decimal(order_p * (Decimal("1") + Decimal(str(self.slippage_pct))), PRICE_QUANT)
        gross = fill_p * Decimal(qty)
        charges = self.costs.compute_buy_decimal(fill_p, qty)
        net_amount = quantize_decimal(gross + charges.total, CASH_QUANT)
        return DecimalOrderExecution(
            symbol=symbol,
            side="BUY",
            quantity=qty,
            order_price=order_p,
            fill_price=fill_p,
            gross_amount=gross,
            charges=charges,
            net_amount=net_amount,
        )

    def execute_sell_decimal(
        self,
        symbol: str,
        quantity: int,
        market_price: Decimal | float | int | str,
    ) -> DecimalOrderExecution:
        """Simulate a SELL order in Decimal arithmetic at fill price - slippage."""
        qty, order_p = self._validate_order_inputs(quantity, market_price)
        fill_p = quantize_decimal(order_p * (Decimal("1") - Decimal(str(self.slippage_pct))), PRICE_QUANT)
        if fill_p <= 0:
            raise ValueError(f"Fill price must stay positive after slippage, got {fill_p!r}")
        gross = fill_p * Decimal(qty)
        charges = self.costs.compute_sell_decimal(fill_p, qty)
        net_amount = quantize_decimal(gross - charges.total, CASH_QUANT)
        if net_amount < 0:
            raise ValueError(f"Sell net proceeds became negative after statutory charges: {net_amount!r}")
        return DecimalOrderExecution(
            symbol=symbol,
            side="SELL",
            quantity=qty,
            order_price=order_p,
            fill_price=fill_p,
            gross_amount=gross,
            charges=charges,
            net_amount=net_amount,
        )

    def execute_buy(
        self,
        symbol: str,
        quantity: int,
        market_price: float,
    ) -> dict:
        """Simulate a BUY order at market price + slippage."""
        exec_res = self.execute_buy_decimal(symbol, quantity, market_price)
        order = {
            "symbol": symbol,
            "side": "BUY",
            "quantity": exec_res.quantity,
            "order_price": float(exec_res.order_price),
            "fill_price": float(quantize_decimal(exec_res.fill_price, CASH_QUANT)),
            "charges": exec_res.charges.as_dict(),
            "total_cost": float(exec_res.net_amount),
            "status": "FILLED",
        }
        self._orders.append(order)
        return order

    def execute_sell(
        self,
        symbol: str,
        quantity: int,
        market_price: float,
    ) -> dict:
        """Simulate a SELL order at market price - slippage."""
        exec_res = self.execute_sell_decimal(symbol, quantity, market_price)
        order = {
            "symbol": symbol,
            "side": "SELL",
            "quantity": exec_res.quantity,
            "order_price": float(exec_res.order_price),
            "fill_price": float(quantize_decimal(exec_res.fill_price, CASH_QUANT)),
            "charges": exec_res.charges.as_dict(),
            "net_proceeds": float(exec_res.net_amount),
            "status": "FILLED",
        }
        self._orders.append(order)
        return order

    @property
    def order_history(self) -> list[dict]:
        return list(self._orders)


# ═══════════════════════════════════════════════════════════════════
# Backtesting Metrics
# ═══════════════════════════════════════════════════════════════════


class BacktestMetrics:
    """Compute backtest performance metrics aligned with Stage 0.3 RiskEngine."""

    RISK_FREE_RATE = 0.06  # 6% for India

    @staticmethod
    def cagr(nav_series: list[float], years: float) -> float:
        """Compound Annual Growth Rate."""
        if len(nav_series) < 2 or years <= 0 or nav_series[0] <= 0 or nav_series[-1] <= 0:
            return 0.0
        return float((nav_series[-1] / nav_series[0]) ** (1.0 / years) - 1.0)

    @staticmethod
    def volatility(returns: np.ndarray) -> float | None:
        """Annualized sample volatility (ddof=1) aligned with RiskEngine."""
        arr = np.asarray(returns, dtype=float)
        arr = arr[np.isfinite(arr)]
        if len(arr) < 2:
            return None
        return float(np.std(arr, ddof=1) * np.sqrt(252.0))

    @staticmethod
    def sharpe_ratio(
        returns: np.ndarray, risk_free: float = 0.06
    ) -> float:
        """Annualized Sharpe ratio using sample std (ddof=1) aligned with RiskEngine."""
        arr = np.asarray(returns, dtype=float)
        arr = arr[np.isfinite(arr)]
        if len(arr) < 2:
            return 0.0
        daily_rf = risk_free / 252.0
        excess = arr - daily_rf
        ex_std = float(np.std(excess, ddof=1))
        if not math.isfinite(ex_std) or ex_std <= 0.0:
            return 0.0
        return float(np.mean(excess) / ex_std * np.sqrt(252.0))

    @staticmethod
    def sortino_ratio(
        returns: np.ndarray, risk_free: float = 0.06
    ) -> float:
        """Annualized Sortino ratio using full-sample LPM2 aligned with RiskEngine."""
        arr = np.asarray(returns, dtype=float)
        arr = arr[np.isfinite(arr)]
        if len(arr) < 2:
            return 0.0
        daily_rf = risk_free / 252.0
        excess = arr - daily_rf
        downside_sq = np.minimum(0.0, excess) ** 2
        dd_daily = float(np.sqrt(np.mean(downside_sq)))
        if not math.isfinite(dd_daily) or dd_daily <= 0.0:
            return 0.0
        return float(np.mean(excess) / dd_daily * np.sqrt(252.0))

    @staticmethod
    def max_drawdown(nav_series: np.ndarray) -> float:
        """Maximum drawdown (negative number)."""
        arr = np.asarray(nav_series, dtype=float)
        if len(arr) == 0 or np.any(arr <= 0) or not np.all(np.isfinite(arr)):
            return 0.0
        peak = np.maximum.accumulate(arr)
        drawdown = (arr - peak) / peak
        return float(drawdown.min())

    @staticmethod
    def win_rate(pnls: list[float]) -> float:
        """Percentage of profitable closed trades."""
        if not pnls:
            return 0.0
        wins = sum(1 for p in pnls if p > 0)
        return wins / len(pnls)

    @staticmethod
    def profit_factor(pnls: list[float]) -> float | None:
        """Gross profits / gross losses (None when losses == 0 to avoid Inf JSON)."""
        profits = sum(p for p in pnls if p > 0)
        losses = abs(sum(p for p in pnls if p < 0))
        if losses == 0:
            return None if profits > 0 else 0.0
        return float(profits / losses)

    def compute_all(
        self,
        nav_series: list[float],
        daily_returns: np.ndarray,
        trade_pnls: list[float],
        years: float,
        benchmark_return: float = 0.0,
        benchmark_cagr: float | None = None,
    ) -> dict:
        """Compute RiskEngine-aligned metrics without non-finite Inf/NaN outputs."""
        nav = np.array(nav_series, dtype=float)
        cagr_val = self.cagr(nav_series, years)
        vol_val = self.volatility(daily_returns)
        max_dd = self.max_drawdown(nav)
        calmar = (
            round(cagr_val / abs(max_dd), 2)
            if max_dd < 0 and math.isfinite(cagr_val)
            else None
        )
        bm_cagr_eff = (
            benchmark_cagr
            if benchmark_cagr is not None
            else (
                float((1.0 + benchmark_return) ** (1.0 / years) - 1.0)
                if years > 0 and (1.0 + benchmark_return) > 0
                else 0.0
            )
        )
        pf = self.profit_factor(trade_pnls)
        return {
            "total_return": round(float(nav[-1] / nav[0] - 1.0), 4) if len(nav) >= 1 and nav[0] > 0 else 0.0,
            "cagr": round(cagr_val, 4),
            "volatility": round(vol_val, 4) if vol_val is not None else None,
            "sharpe_ratio": round(self.sharpe_ratio(daily_returns), 2),
            "sortino_ratio": round(self.sortino_ratio(daily_returns), 2),
            "max_drawdown": round(max_dd, 4),
            "calmar_ratio": calmar,
            "win_rate": round(self.win_rate(trade_pnls), 4),
            "profit_factor": round(pf, 2) if pf is not None else None,
            "total_trades": len(trade_pnls),
            "benchmark_return": round(benchmark_return, 4),
            "benchmark_cagr": round(bm_cagr_eff, 4),
            "alpha": round(cagr_val - bm_cagr_eff, 4),
        }
