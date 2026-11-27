"""
ArthNex AI — Portfolio Manager

Portfolio accounting, position sizing, and optimization
for Indian equity markets with ₹5,000 capital constraints.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════
# Indian Trading Cost Model
# ═══════════════════════════════════════════════════════════════════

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

    def compute_buy(self, price: float, quantity: int) -> TradingCharges:
        """Compute charges for a BUY delivery order."""
        turnover = price * quantity
        charges = TradingCharges()

        charges.brokerage = max(
            self.flat_brokerage, turnover * self.brokerage_pct
        )
        charges.stt = 0  # No STT on buy for delivery
        charges.exchange_charges = turnover * self.exchange_charges_pct
        charges.sebi_fee = turnover * self.sebi_fee_pct
        charges.gst = (
            charges.brokerage + charges.exchange_charges + charges.sebi_fee
        ) * self.gst_pct
        charges.stamp_duty = turnover * self.stamp_duty_buy_pct
        charges.total = (
            charges.brokerage + charges.stt + charges.exchange_charges
            + charges.sebi_fee + charges.gst + charges.stamp_duty
        )
        return charges

    def compute_sell(self, price: float, quantity: int) -> TradingCharges:
        """Compute charges for a SELL delivery order."""
        turnover = price * quantity
        charges = TradingCharges()

        charges.brokerage = max(
            self.flat_brokerage, turnover * self.brokerage_pct
        )
        charges.stt = turnover * self.stt_delivery_sell_pct
        charges.exchange_charges = turnover * self.exchange_charges_pct
        charges.sebi_fee = turnover * self.sebi_fee_pct
        charges.gst = (
            charges.brokerage + charges.exchange_charges + charges.sebi_fee
        ) * self.gst_pct
        charges.stamp_duty = 0  # No stamp duty on sell
        charges.total = (
            charges.brokerage + charges.stt + charges.exchange_charges
            + charges.sebi_fee + charges.gst + charges.stamp_duty
        )
        return charges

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
        cost_model: Optional[IndianTradingCosts] = None,
    ):
        self.slippage_pct = slippage_pct
        self.costs = cost_model or IndianTradingCosts(flat_brokerage=0)
        self._orders: list[dict] = []

    def execute_buy(
        self,
        symbol: str,
        quantity: int,
        market_price: float,
    ) -> dict:
        """Simulate a BUY order at market price + slippage."""
        fill_price = market_price * (1 + self.slippage_pct)
        charges = self.costs.compute_buy(fill_price, quantity)
        total_cost = fill_price * quantity + charges.total

        order = {
            "symbol": symbol,
            "side": "BUY",
            "quantity": quantity,
            "order_price": market_price,
            "fill_price": round(fill_price, 2),
            "charges": charges.as_dict(),
            "total_cost": round(total_cost, 2),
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
        fill_price = market_price * (1 - self.slippage_pct)
        charges = self.costs.compute_sell(fill_price, quantity)
        proceeds = fill_price * quantity - charges.total

        order = {
            "symbol": symbol,
            "side": "SELL",
            "quantity": quantity,
            "order_price": market_price,
            "fill_price": round(fill_price, 2),
            "charges": charges.as_dict(),
            "net_proceeds": round(proceeds, 2),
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
    """Compute all backtest performance metrics."""

    RISK_FREE_RATE = 0.06  # 6% for India

    @staticmethod
    def cagr(nav_series: list[float], years: float) -> float:
        """Compound Annual Growth Rate."""
        if years <= 0 or nav_series[0] <= 0:
            return 0.0
        return float((nav_series[-1] / nav_series[0]) ** (1 / years) - 1)

    @staticmethod
    def sharpe_ratio(
        returns: np.ndarray, risk_free: float = 0.06
    ) -> float:
        """Annualized Sharpe ratio."""
        daily_rf = risk_free / 252
        excess = returns - daily_rf
        if excess.std() == 0:
            return 0.0
        return float(excess.mean() / excess.std() * np.sqrt(252))

    @staticmethod
    def sortino_ratio(
        returns: np.ndarray, risk_free: float = 0.06
    ) -> float:
        """Annualized Sortino ratio (downside-risk adjusted)."""
        daily_rf = risk_free / 252
        excess = returns - daily_rf
        downside = excess[excess < 0]
        if len(downside) == 0 or downside.std() == 0:
            return 0.0
        return float(excess.mean() / downside.std() * np.sqrt(252))

    @staticmethod
    def max_drawdown(nav_series: np.ndarray) -> float:
        """Maximum drawdown (negative number)."""
        peak = np.maximum.accumulate(nav_series)
        drawdown = (nav_series - peak) / peak
        return float(drawdown.min())

    @staticmethod
    def win_rate(pnls: list[float]) -> float:
        """Percentage of profitable trades."""
        if not pnls:
            return 0.0
        wins = sum(1 for p in pnls if p > 0)
        return wins / len(pnls)

    @staticmethod
    def profit_factor(pnls: list[float]) -> float:
        """Gross profits / gross losses."""
        profits = sum(p for p in pnls if p > 0)
        losses = abs(sum(p for p in pnls if p < 0))
        if losses == 0:
            return float("inf") if profits > 0 else 0.0
        return profits / losses

    def compute_all(
        self,
        nav_series: list[float],
        daily_returns: np.ndarray,
        trade_pnls: list[float],
        years: float,
        benchmark_return: float = 0.0,
    ) -> dict:
        """Compute all metrics."""
        nav = np.array(nav_series)
        return {
            "total_return": round(float(nav[-1] / nav[0] - 1), 4),
            "cagr": round(self.cagr(nav_series, years), 4),
            "sharpe_ratio": round(self.sharpe_ratio(daily_returns), 2),
            "sortino_ratio": round(self.sortino_ratio(daily_returns), 2),
            "max_drawdown": round(self.max_drawdown(nav), 4),
            "win_rate": round(self.win_rate(trade_pnls), 4),
            "profit_factor": round(self.profit_factor(trade_pnls), 2),
            "total_trades": len(trade_pnls),
            "benchmark_return": round(benchmark_return, 4),
            "alpha": round(
                self.cagr(nav_series, years) - benchmark_return, 4
            ),
        }
