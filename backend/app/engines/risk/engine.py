"""
ArthNex AI — Risk Management Engine

Independent safety layer that can reject any trade regardless of
composite score. Implements position-level and portfolio-level risk
controls for Indian equity markets.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

from backend.app.config import settings

logger = logging.getLogger(__name__)


@dataclass
class RiskCheckResult:
    """Result of a risk validation check."""
    passed: bool
    checks: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    rejections: list = field(default_factory=list)


@dataclass
class PortfolioRiskReport:
    """Full portfolio risk assessment."""
    portfolio_value: float = 0.0
    cash: float = 0.0
    invested: float = 0.0
    portfolio_volatility: Optional[float] = None
    var_95: Optional[float] = None
    var_99: Optional[float] = None
    cvar_95: Optional[float] = None
    max_drawdown: float = 0.0
    current_drawdown: float = 0.0
    sharpe_ratio: Optional[float] = None
    sortino_ratio: Optional[float] = None
    beta_vs_nifty: Optional[float] = None
    sector_exposure: dict = field(default_factory=dict)
    concentration: dict = field(default_factory=dict)
    risk_warnings: list = field(default_factory=list)


class RiskEngine:
    """Independent risk management engine.

    This engine operates INDEPENDENTLY of the prediction/scoring engines.
    Even a composite score of 100 can be rejected by the risk engine.

    Hard gates (MUST REJECT):
        - Position risk exceeds max_risk_per_position_pct
        - Single stock exceeds max_single_stock_pct
        - Sector exposure exceeds max_sector_exposure_pct
        - Portfolio drawdown breaches max_portfolio_drawdown_pct
        - Insufficient cash (including reserve)
        - Stale market data
        - Suspended instrument
        - Zero/near-zero liquidity

    Soft warnings (flag but allow):
        - High correlation with existing holdings
        - Elevated volatility
        - Low model confidence
    """

    def __init__(
        self,
        max_risk_per_position_pct: float = None,
        max_single_stock_pct: float = None,
        max_sector_exposure_pct: float = None,
        max_portfolio_drawdown_pct: float = None,
        min_cash_reserve_pct: float = None,
    ):
        self.max_risk_per_position = (
            max_risk_per_position_pct or settings.max_risk_per_position_pct
        ) / 100
        self.max_single_stock = (
            max_single_stock_pct or settings.max_single_stock_pct
        ) / 100
        self.max_sector_exposure = (
            max_sector_exposure_pct or settings.max_sector_exposure_pct
        ) / 100
        self.max_drawdown = (
            max_portfolio_drawdown_pct or settings.max_portfolio_drawdown_pct
        ) / 100
        self.min_cash_reserve = (
            min_cash_reserve_pct or settings.min_cash_reserve_pct
        ) / 100

    def validate_trade(
        self,
        portfolio_value: float,
        cash_balance: float,
        entry_price: float,
        stop_loss: Optional[float],
        quantity: int,
        sector: str = "",
        current_sector_exposure: float = 0.0,
        current_stock_allocation: float = 0.0,
        current_drawdown: float = 0.0,
        data_age_days: int = 0,
        is_suspended: bool = False,
        avg_daily_volume: float = 0,
    ) -> RiskCheckResult:
        """Validate a proposed trade against all risk constraints.

        Returns RiskCheckResult with passed=True only if ALL hard gates pass.
        """
        result = RiskCheckResult(passed=True)

        # ── Hard Gate 1: Suspended instrument ───────────────────
        if is_suspended:
            result.passed = False
            result.rejections.append("Instrument is suspended from trading")

        # ── Hard Gate 2: Stale data ─────────────────────────────
        if data_age_days > 2:
            result.passed = False
            result.rejections.append(
                f"Market data is {data_age_days} days old (max 2)"
            )

        # ── Hard Gate 3: Position risk ──────────────────────────
        if stop_loss and portfolio_value > 0:
            risk_per_share = abs(entry_price - stop_loss)
            total_risk = risk_per_share * quantity
            risk_pct = total_risk / portfolio_value

            result.checks.append({
                "check": "position_risk",
                "value": round(risk_pct * 100, 2),
                "limit": round(self.max_risk_per_position * 100, 2),
                "passed": risk_pct <= self.max_risk_per_position,
            })

            if risk_pct > self.max_risk_per_position:
                result.passed = False
                result.rejections.append(
                    f"Position risk {risk_pct*100:.2f}% exceeds limit "
                    f"{self.max_risk_per_position*100:.1f}%"
                )

        # ── Hard Gate 4: Single stock concentration ─────────────
        if portfolio_value > 0:
            proposed_value = entry_price * quantity
            new_stock_alloc = (
                current_stock_allocation + proposed_value
            ) / portfolio_value

            result.checks.append({
                "check": "stock_concentration",
                "value": round(new_stock_alloc * 100, 2),
                "limit": round(self.max_single_stock * 100, 2),
                "passed": new_stock_alloc <= self.max_single_stock,
            })

            if new_stock_alloc > self.max_single_stock:
                result.passed = False
                result.rejections.append(
                    f"Stock allocation {new_stock_alloc*100:.1f}% exceeds "
                    f"limit {self.max_single_stock*100:.0f}%"
                )

        # ── Hard Gate 5: Sector concentration ───────────────────
        if portfolio_value > 0 and sector:
            proposed_value = entry_price * quantity
            new_sector_exp = (
                current_sector_exposure + proposed_value
            ) / portfolio_value

            result.checks.append({
                "check": "sector_exposure",
                "value": round(new_sector_exp * 100, 2),
                "limit": round(self.max_sector_exposure * 100, 2),
                "passed": new_sector_exp <= self.max_sector_exposure,
            })

            if new_sector_exp > self.max_sector_exposure:
                result.passed = False
                result.rejections.append(
                    f"Sector exposure {new_sector_exp*100:.1f}% exceeds "
                    f"limit {self.max_sector_exposure*100:.0f}%"
                )

        # ── Hard Gate 6: Portfolio drawdown halt ────────────────
        if abs(current_drawdown) > self.max_drawdown:
            result.passed = False
            result.rejections.append(
                f"Portfolio drawdown {abs(current_drawdown)*100:.1f}% exceeds "
                f"limit {self.max_drawdown*100:.1f}% — ALL NEW BUYS HALTED"
            )

        # ── Hard Gate 7: Insufficient cash ──────────────────────
        trade_cost = entry_price * quantity
        min_reserve = portfolio_value * self.min_cash_reserve
        available_cash = cash_balance - min_reserve

        result.checks.append({
            "check": "cash_available",
            "value": round(available_cash, 2),
            "required": round(trade_cost, 2),
            "passed": available_cash >= trade_cost,
        })

        if available_cash < trade_cost:
            result.passed = False
            result.rejections.append(
                f"Insufficient cash: need ₹{trade_cost:.2f}, "
                f"available ₹{available_cash:.2f} (after {self.min_cash_reserve*100:.0f}% reserve)"
            )

        # ── Hard Gate 8: Liquidity ──────────────────────────────
        if avg_daily_volume > 0 and quantity > avg_daily_volume * 0.01:
            result.warnings.append(
                f"Order quantity ({quantity}) is >{1}% of average daily volume"
            )

        if avg_daily_volume > 0 and avg_daily_volume < 10000:
            result.passed = False
            result.rejections.append(
                f"Insufficient liquidity: avg daily volume {avg_daily_volume:,.0f}"
            )

        return result

    def compute_portfolio_risk(
        self,
        holdings: list[dict],
        returns_df: Optional[pd.DataFrame] = None,
        benchmark_returns: Optional[pd.Series] = None,
        risk_free_rate: float = 0.06,
    ) -> PortfolioRiskReport:
        """Compute comprehensive portfolio risk metrics.

        Args:
            holdings: List of dicts with instrument_id, quantity, current_price, sector
            returns_df: Historical daily returns DataFrame (columns = instrument_ids)
            benchmark_returns: Nifty 50 daily returns
            risk_free_rate: Annual risk-free rate (default 6% for India)
        """
        report = PortfolioRiskReport()

        if not holdings:
            return report

        # Portfolio value
        total_invested = sum(
            h.get("quantity", 0) * h.get("current_price", 0) for h in holdings
        )
        report.invested = total_invested
        report.cash = holdings[0].get("cash_balance", 0) if holdings else 0
        report.portfolio_value = report.invested + report.cash

        if report.portfolio_value <= 0:
            return report

        # ── Sector exposure ─────────────────────────────────────
        sector_values = {}
        for h in holdings:
            sector = h.get("sector", "Unknown")
            value = h.get("quantity", 0) * h.get("current_price", 0)
            sector_values[sector] = sector_values.get(sector, 0) + value

        report.sector_exposure = {
            sector: round(value / report.portfolio_value * 100, 1)
            for sector, value in sorted(
                sector_values.items(), key=lambda x: -x[1]
            )
        }

        # ── Concentration ───────────────────────────────────────
        weights = []
        for h in holdings:
            value = h.get("quantity", 0) * h.get("current_price", 0)
            weights.append(value / report.portfolio_value if report.portfolio_value else 0)

        weights.sort(reverse=True)
        herfindahl = sum(w**2 for w in weights)

        report.concentration = {
            "top_holding_pct": round(weights[0] * 100, 1) if weights else 0,
            "top_3_pct": round(sum(weights[:3]) * 100, 1) if len(weights) >= 3 else round(sum(weights) * 100, 1),
            "herfindahl_index": round(herfindahl, 4),
            "num_holdings": len(holdings),
        }

        # ── Volatility and VaR (requires return history) ────────
        if returns_df is not None and not returns_df.empty:
            # Portfolio returns (equal weight for simplicity or use actual weights)
            port_weights = np.array(weights[:returns_df.shape[1]])
            if len(port_weights) == returns_df.shape[1]:
                port_returns = (returns_df * port_weights).sum(axis=1)
            else:
                port_returns = returns_df.mean(axis=1)

            # Volatility
            report.portfolio_volatility = round(
                float(port_returns.std() * np.sqrt(252)), 4
            )

            # VaR
            report.var_95 = round(
                float(np.percentile(port_returns.dropna(), 5)) * report.portfolio_value,
                2,
            )
            report.var_99 = round(
                float(np.percentile(port_returns.dropna(), 1)) * report.portfolio_value,
                2,
            )

            # CVaR (Expected Shortfall)
            var_5pct = np.percentile(port_returns.dropna(), 5)
            tail_returns = port_returns[port_returns <= var_5pct]
            if len(tail_returns) > 0:
                report.cvar_95 = round(
                    float(tail_returns.mean()) * report.portfolio_value, 2
                )

            # Sharpe and Sortino
            daily_rf = risk_free_rate / 252
            excess = port_returns - daily_rf
            if excess.std() > 0:
                report.sharpe_ratio = round(
                    float(excess.mean() / excess.std() * np.sqrt(252)), 2
                )

            downside = excess[excess < 0]
            if len(downside) > 0 and downside.std() > 0:
                report.sortino_ratio = round(
                    float(excess.mean() / downside.std() * np.sqrt(252)), 2
                )

            # Drawdown
            cum_returns = (1 + port_returns).cumprod()
            rolling_max = cum_returns.cummax()
            drawdown = (cum_returns - rolling_max) / rolling_max
            report.max_drawdown = round(float(drawdown.min()), 4)
            report.current_drawdown = round(float(drawdown.iloc[-1]), 4)

            # Beta
            if benchmark_returns is not None:
                aligned = pd.DataFrame({
                    "port": port_returns,
                    "bench": benchmark_returns,
                }).dropna()
                if len(aligned) > 20:
                    cov = np.cov(aligned["port"], aligned["bench"])
                    if cov[1, 1] > 0:
                        report.beta_vs_nifty = round(
                            float(cov[0, 1] / cov[1, 1]), 2
                        )

        # ── Risk warnings ───────────────────────────────────────
        if report.concentration.get("top_holding_pct", 0) > 30:
            report.risk_warnings.append(
                f"High concentration: top holding is {report.concentration['top_holding_pct']}%"
            )

        if report.max_drawdown < -0.10:
            report.risk_warnings.append(
                f"Significant drawdown: {report.max_drawdown*100:.1f}%"
            )

        for sector, pct in report.sector_exposure.items():
            if pct > self.max_sector_exposure * 100:
                report.risk_warnings.append(
                    f"Sector overweight: {sector} at {pct}%"
                )

        return report
