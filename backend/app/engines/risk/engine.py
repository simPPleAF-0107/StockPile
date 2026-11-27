"""
StockPile — Risk Management Engine

Independent safety layer that can reject any trade regardless of
composite score. Implements position-level and portfolio-level risk
controls for Indian equity markets (`PAPER` mode enforced).
"""
from __future__ import annotations

import logging
import math
import numbers
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd

from backend.app.config import settings

logger = logging.getLogger(__name__)


def _is_finite_num(val: Any) -> bool:
    return (
        val is not None
        and not isinstance(val, bool)
        and isinstance(val, numbers.Real | Decimal)
        and math.isfinite(float(val))
    )


@dataclass
class RiskCheckResult:
    """Result of a risk validation check."""

    passed: bool
    checks: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    rejections: list = field(default_factory=list)
    missing_fields: list[str] = field(default_factory=list)
    data_coverage: float = 1.0
    insufficient_evidence: bool = False
    data_quality: dict = field(default_factory=dict)


@dataclass
class PortfolioRiskReport:
    """Full portfolio risk assessment."""

    portfolio_value: float = 0.0
    cash: float = 0.0
    invested: float = 0.0
    portfolio_volatility: float | None = None
    var_95: float | None = None
    var_99: float | None = None
    cvar_95: float | None = None
    max_drawdown: float = 0.0
    current_drawdown: float = 0.0
    sharpe_ratio: float | None = None
    sortino_ratio: float | None = None
    beta_vs_nifty: float | None = None
    sector_exposure: dict = field(default_factory=dict)
    concentration: dict = field(default_factory=dict)
    risk_warnings: list = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    data_coverage: float = 0.0
    insufficient_evidence: bool = False
    missing_fields: list[str] = field(default_factory=list)
    data_quality: dict = field(default_factory=dict)


class RiskEngine:
    """Independent risk management engine.

    Operates independently of prediction/scoring engines with hard pre-trade
    gates enforcing Risk Policy defaults.
    """

    def __init__(
        self,
        max_risk_per_position_pct: float | None = None,
        max_single_stock_pct: float | None = None,
        max_sector_exposure_pct: float | None = None,
        max_portfolio_drawdown_pct: float | None = None,
        min_cash_reserve_pct: float | None = None,
    ):
        raw_params = {
            "max_risk_per_position_pct": (
                max_risk_per_position_pct
                if max_risk_per_position_pct is not None
                else settings.max_risk_per_position_pct
            ),
            "max_single_stock_pct": (
                max_single_stock_pct
                if max_single_stock_pct is not None
                else settings.max_single_stock_pct
            ),
            "max_sector_exposure_pct": (
                max_sector_exposure_pct
                if max_sector_exposure_pct is not None
                else settings.max_sector_exposure_pct
            ),
            "max_portfolio_drawdown_pct": (
                max_portfolio_drawdown_pct
                if max_portfolio_drawdown_pct is not None
                else settings.max_portfolio_drawdown_pct
            ),
            "min_cash_reserve_pct": (
                min_cash_reserve_pct
                if min_cash_reserve_pct is not None
                else settings.min_cash_reserve_pct
            ),
        }
        for name, val in raw_params.items():
            if not _is_finite_num(val) or float(val) < 0 or float(val) > 100:
                raise ValueError(f"Invalid risk threshold {name}={val!r}; expected [0, 100]")

        self.max_risk_per_position = float(raw_params["max_risk_per_position_pct"]) / 100.0
        self.max_single_stock = float(raw_params["max_single_stock_pct"]) / 100.0
        self.max_sector_exposure = float(raw_params["max_sector_exposure_pct"]) / 100.0
        self.max_drawdown = float(raw_params["max_portfolio_drawdown_pct"]) / 100.0
        self.min_cash_reserve = float(raw_params["min_cash_reserve_pct"]) / 100.0

    def validate_trade(
        self,
        portfolio_value: float,
        cash_balance: float,
        entry_price: float,
        stop_loss: float | None,
        quantity: int,
        sector: str = "",
        current_sector_exposure: float = 0.0,
        current_stock_allocation: float = 0.0,
        current_drawdown: float = 0.0,
        data_age_days: int = 0,
        is_suspended: bool = False,
        avg_daily_volume: float | None = None,
    ) -> RiskCheckResult:
        """Validate a proposed long equity trade against all hard risk gates."""
        result = RiskCheckResult(passed=True)
        missing_fields: list[str] = []

        # Gate 0: Structural & numeric bounds
        valid_inputs = True
        if not _is_finite_num(portfolio_value) or float(portfolio_value) <= 0:
            result.passed = False
            result.rejections.append(f"Invalid portfolio_value={portfolio_value!r}; must be > 0")
            valid_inputs = False
        if not _is_finite_num(cash_balance) or float(cash_balance) < 0:
            result.passed = False
            result.rejections.append(f"Invalid cash_balance={cash_balance!r}; must be >= 0")
            valid_inputs = False
        if not _is_finite_num(entry_price) or float(entry_price) <= 0:
            result.passed = False
            result.rejections.append(f"Invalid entry_price={entry_price!r}; must be > 0")
            valid_inputs = False
        if isinstance(quantity, bool) or not isinstance(quantity, numbers.Integral) or int(quantity) <= 0:
            result.passed = False
            result.rejections.append(f"Invalid quantity={quantity!r}; must be positive integer")
            valid_inputs = False
        if not _is_finite_num(current_stock_allocation) or float(current_stock_allocation) < 0:
            result.passed = False
            result.rejections.append("Invalid negative current_stock_allocation")
            valid_inputs = False
        if not _is_finite_num(current_sector_exposure) or float(current_sector_exposure) < 0:
            result.passed = False
            result.rejections.append("Invalid negative current_sector_exposure")
            valid_inputs = False

        # Gate 1: Suspended instrument
        if is_suspended:
            result.passed = False
            result.rejections.append("Instrument is suspended from trading")

        # Gate 2: Stale or negative-age data
        if not _is_finite_num(data_age_days) or int(data_age_days) < 0 or int(data_age_days) > 2:
            result.passed = False
            result.rejections.append(f"Market data age {data_age_days} days invalid (max 2)")

        # Gate 3: Position risk (long-only: 0 < stop_loss < entry_price)
        if stop_loss is None:
            result.passed = False
            result.rejections.append("Missing stop_loss; position risk cannot be bounded")
            missing_fields.append("stop_loss")
            result.insufficient_evidence = True
        elif not _is_finite_num(stop_loss) or float(stop_loss) <= 0 or (
            _is_finite_num(entry_price) and float(entry_price) > 0 and float(stop_loss) >= float(entry_price)
        ):
            result.passed = False
            result.rejections.append(
                f"Invalid long-only stop_loss={stop_loss!r} for entry_price={entry_price!r}"
            )
        elif valid_inputs:
            risk_per_share = abs(float(entry_price) - float(stop_loss))
            total_risk = risk_per_share * quantity
            risk_pct = total_risk / float(portfolio_value)
            passed_gate = risk_pct <= self.max_risk_per_position
            result.checks.append({
                "check": "position_risk",
                "value": round(risk_pct * 100, 2),
                "limit": round(self.max_risk_per_position * 100, 2),
                "passed": passed_gate,
            })
            if not passed_gate:
                result.passed = False
                result.rejections.append(
                    f"Position risk {risk_pct * 100:.2f}% exceeds limit "
                    f"{self.max_risk_per_position * 100:.1f}%"
                )

        # Gate 4: Single stock concentration
        if valid_inputs:
            proposed_value = float(entry_price) * quantity
            new_stock_alloc = (float(current_stock_allocation) + proposed_value) / float(
                portfolio_value
            )
            passed_gate = new_stock_alloc <= self.max_single_stock
            result.checks.append({
                "check": "stock_concentration",
                "value": round(new_stock_alloc * 100, 2),
                "limit": round(self.max_single_stock * 100, 2),
                "passed": passed_gate,
            })
            if not passed_gate:
                result.passed = False
                result.rejections.append(
                    f"Stock allocation {new_stock_alloc * 100:.1f}% exceeds "
                    f"limit {self.max_single_stock * 100:.0f}%"
                )

        # Gate 5: Sector concentration
        if not sector:
            missing_fields.append("sector")
            result.warnings.append("Sector missing; sector exposure gate checked conservatively")
        if valid_inputs and (sector or float(current_sector_exposure) > 0):
            proposed_value = float(entry_price) * quantity
            new_sector_exp = (float(current_sector_exposure) + proposed_value) / float(
                portfolio_value
            )
            passed_gate = new_sector_exp <= self.max_sector_exposure
            result.checks.append({
                "check": "sector_exposure",
                "value": round(new_sector_exp * 100, 2),
                "limit": round(self.max_sector_exposure * 100, 2),
                "passed": passed_gate,
            })
            if not passed_gate:
                result.passed = False
                result.rejections.append(
                    f"Sector exposure {new_sector_exp * 100:.1f}% exceeds "
                    f"limit {self.max_sector_exposure * 100:.0f}%"
                )

        # Gate 6: Portfolio drawdown halt
        if not _is_finite_num(current_drawdown):
            result.passed = False
            result.rejections.append(f"Invalid current_drawdown={current_drawdown!r}")
        else:
            dd_abs = abs(float(current_drawdown))
            passed_dd = dd_abs <= self.max_drawdown
            result.checks.append({
                "check": "portfolio_drawdown",
                "value": round(dd_abs * 100, 2),
                "limit": round(self.max_drawdown * 100, 2),
                "passed": passed_dd,
            })
            if not passed_dd:
                result.passed = False
                result.rejections.append(
                    f"Portfolio drawdown {dd_abs * 100:.1f}% exceeds "
                    f"limit {self.max_drawdown * 100:.1f}% — ALL NEW BUYS HALTED"
                )

        # Gate 7: Cash reserve
        if valid_inputs:
            trade_cost = float(entry_price) * quantity
            min_reserve = float(portfolio_value) * self.min_cash_reserve
            available_cash = float(cash_balance) - min_reserve
            passed_cash = available_cash >= trade_cost
            result.checks.append({
                "check": "cash_available",
                "value": round(available_cash, 2),
                "required": round(trade_cost, 2),
                "passed": passed_cash,
            })
            if not passed_cash:
                result.passed = False
                result.rejections.append(
                    f"Insufficient cash: need INR {trade_cost:.2f}, "
                    f"available INR {available_cash:.2f} (after {self.min_cash_reserve * 100:.0f}% reserve)"
                )

        # Gate 8: Liquidity (fail-closed when missing or <= 0 or < 10,000 shares)
        if avg_daily_volume is None:
            result.passed = False
            result.rejections.append("Missing liquidity data: avg_daily_volume required")
            missing_fields.append("avg_daily_volume")
            result.insufficient_evidence = True
        elif not _is_finite_num(avg_daily_volume) or float(avg_daily_volume) <= 0:
            result.passed = False
            result.rejections.append(
                f"Insufficient liquidity: avg_daily_volume={avg_daily_volume!r}"
            )
        else:
            adv = float(avg_daily_volume)
            passed_liq = adv >= 10_000.0
            result.checks.append({
                "check": "liquidity",
                "value": round(adv, 0),
                "limit": 10_000,
                "passed": passed_liq,
            })
            if not passed_liq:
                result.passed = False
                result.rejections.append(
                    f"Insufficient liquidity: avg daily volume {adv:,.0f} (< 10,000)"
                )
            elif valid_inputs and quantity > adv * 0.01:
                result.warnings.append(
                    f"Order quantity ({quantity}) is >1% of average daily volume"
                )

        result.missing_fields = missing_fields
        expected_gate_fields = 3  # stop_loss, sector, avg_daily_volume
        result.data_coverage = round(
            (expected_gate_fields - len(missing_fields)) / expected_gate_fields, 4
        )
        result.data_quality = {
            "sufficient": not result.insufficient_evidence,
            "missing_fields": list(missing_fields),
        }
        return result

    def compute_portfolio_risk(
        self,
        holdings: list[dict],
        returns_df: pd.DataFrame | None = None,
        benchmark_returns: pd.Series | None = None,
        risk_free_rate: float = 0.06,
        cash_balance: float | None = None,
    ) -> PortfolioRiskReport:
        """Compute portfolio risk metrics with ID-aligned weights and explicit cash handling.

        Cash is explicitly modeled at a 0% yield assumption when cash interest is unavailable.
        """
        report = PortfolioRiskReport()

        if cash_balance is not None:
            cash = float(cash_balance)
        elif holdings:
            cash = float(holdings[0].get("cash_balance", 0.0) or 0.0)
        else:
            cash = 0.0

        report.cash = round(cash, 2)

        if not holdings:
            report.invested = 0.0
            report.portfolio_value = round(max(0.0, cash), 2)
            report.concentration = {
                "top_holding_pct": 0.0,
                "top_3_pct": 0.0,
                "herfindahl_index": 0.0,
                "num_holdings": 0,
            }
            if cash > 0:
                msg = "Cash balance modeled at assumed 0% yield (cash yield unavailable)"
                report.warnings.append(msg)
            report.data_coverage = 1.0 if cash >= 0 else 0.0
            report.insufficient_evidence = cash <= 0
            report.data_quality = {
                "holdings_count": 0,
                "cash_yield_assumed": 0.0,
                "sufficient": cash > 0,
            }
            return report

        # Aggregate values by instrument_id and sector
        id_values: dict[Any, float] = {}
        sector_values: dict[str, float] = {}
        total_invested = 0.0

        for idx, h in enumerate(holdings):
            qty = float(h.get("quantity", 0) or 0)
            price = float(h.get("current_price", 0) or 0)
            val = qty * price
            total_invested += val

            inst_id = h.get("instrument_id", f"_pos_{idx}")
            id_values[inst_id] = id_values.get(inst_id, 0.0) + val

            sector = h.get("sector") or "Unknown"
            sector_values[sector] = sector_values.get(sector, 0.0) + val

        report.invested = round(total_invested, 2)
        report.portfolio_value = round(total_invested + cash, 2)

        if report.portfolio_value <= 0:
            report.insufficient_evidence = True
            report.warnings.append("Portfolio total value <= 0; risk metrics unavailable")
            report.risk_warnings.append("Portfolio total value <= 0; risk metrics unavailable")
            return report

        if cash > 0:
            report.warnings.append(
                "Cash balance modeled at assumed 0% yield (cash yield unavailable)"
            )

        # Sector exposure
        report.sector_exposure = {
            sector: round(value / report.portfolio_value * 100.0, 1)
            for sector, value in sorted(sector_values.items(), key=lambda x: -x[1])
        }

        # Weights mapped strictly by instrument_id; sort copy ONLY for concentration
        weight_map = {
            inst_id: value / report.portfolio_value for inst_id, value in id_values.items()
        }
        sorted_weights = sorted(weight_map.values(), reverse=True)
        herfindahl = sum(w**2 for w in sorted_weights)

        report.concentration = {
            "top_holding_pct": round(sorted_weights[0] * 100.0, 1) if sorted_weights else 0.0,
            "top_3_pct": (
                round(sum(sorted_weights[:3]) * 100.0, 1)
                if len(sorted_weights) >= 3
                else round(sum(sorted_weights) * 100.0, 1)
            ),
            "herfindahl_index": round(herfindahl, 4),
            "num_holdings": len(id_values),
        }

        # Historical return risk metrics aligned strictly by instrument_id column name
        missing_fields: list[str] = []
        matched_weight = 0.0

        if returns_df is not None and not returns_df.empty:
            common_ids = [inst_id for inst_id in weight_map if inst_id in returns_df.columns]
            missing_ids = [inst_id for inst_id in weight_map if inst_id not in returns_df.columns]
            if missing_ids:
                missing_fields.extend(f"returns:{mid}" for mid in missing_ids)
                msg = f"Missing return history for instrument_ids: {missing_ids}"
                report.warnings.append(msg)
                report.risk_warnings.append(msg)

            if common_ids:
                aligned_rets = returns_df[common_ids].apply(pd.to_numeric, errors="coerce").dropna()
                w_vec = np.array([weight_map[i] for i in common_ids], dtype=float)
                matched_weight = float(w_vec.sum())
                port_arr = aligned_rets.to_numpy(dtype=float) @ w_vec
                port_returns = pd.Series(port_arr, index=aligned_rets.index)
                n_obs = len(port_returns)

                if n_obs >= 2:
                    report.portfolio_volatility = round(
                        float(port_returns.std(ddof=1) * np.sqrt(252.0)), 4
                    )

                    daily_rf = risk_free_rate / 252.0
                    excess = port_returns - daily_rf
                    ex_std = float(excess.std(ddof=1))
                    if ex_std > 0:
                        report.sharpe_ratio = round(
                            float(excess.mean() / ex_std * np.sqrt(252.0)), 2
                        )

                    downside_sq = np.minimum(0.0, excess.to_numpy(dtype=float)) ** 2
                    dd_daily = float(np.sqrt(np.mean(downside_sq)))
                    if dd_daily > 0:
                        report.sortino_ratio = round(
                            float(excess.mean() / dd_daily * np.sqrt(252.0)), 2
                        )

                    wealth = np.concatenate(
                        ([1.0], np.cumprod(1.0 + port_returns.to_numpy(dtype=float)))
                    )
                    peaks = np.maximum.accumulate(wealth)
                    drawdown = (wealth - peaks) / peaks
                    report.max_drawdown = round(float(drawdown.min()), 4)
                    report.current_drawdown = round(float(drawdown[-1]), 4)
                else:
                    report.warnings.append("Fewer than 2 aligned return sessions for volatility/Sharpe")

                if n_obs >= 20:
                    q5 = float(np.percentile(port_returns, 5))
                    q1 = float(np.percentile(port_returns, 1))
                    report.var_95 = round(q5 * report.portfolio_value, 2)
                    report.var_99 = round(q1 * report.portfolio_value, 2)
                    tail = port_returns[port_returns <= q5]
                    if len(tail) > 0:
                        report.cvar_95 = round(
                            float(tail.mean()) * report.portfolio_value, 2
                        )
                else:
                    report.warnings.append("Fewer than 20 aligned return sessions for VaR/CVaR")

                if benchmark_returns is not None:
                    aligned_bm = pd.DataFrame({
                        "port": port_returns,
                        "bench": pd.to_numeric(benchmark_returns, errors="coerce"),
                    }).dropna()
                    if len(aligned_bm) >= 20:
                        cov = np.cov(aligned_bm["port"], aligned_bm["bench"], ddof=1)
                        if cov[1, 1] > 0:
                            report.beta_vs_nifty = round(float(cov[0, 1] / cov[1, 1]), 2)
            else:
                report.insufficient_evidence = True
                report.warnings.append("No holding instrument_ids matched returns_df columns")
        else:
            missing_fields.append("returns_df")
            report.insufficient_evidence = True
            report.warnings.append("Return history unavailable; volatility/VaR/Sharpe omitted")

        invested_weight = total_invested / report.portfolio_value
        coverage = matched_weight / invested_weight if invested_weight > 0 else 1.0
        report.data_coverage = round(min(1.0, max(0.0, coverage)), 4)
        report.missing_fields = missing_fields
        report.data_quality = {
            "holdings_count": len(id_values),
            "cash_yield_assumed": 0.0,
            "matched_invested_coverage": report.data_coverage,
            "sufficient": not report.insufficient_evidence,
        }

        # Policy warnings
        if report.concentration.get("top_holding_pct", 0) > 30:
            msg = f"High concentration: top holding is {report.concentration['top_holding_pct']}%"
            report.risk_warnings.append(msg)
            report.warnings.append(msg)

        if report.max_drawdown < -0.10:
            msg = f"Significant drawdown: {report.max_drawdown * 100:.1f}%"
            report.risk_warnings.append(msg)
            report.warnings.append(msg)

        for sector, pct in report.sector_exposure.items():
            if pct > self.max_sector_exposure * 100:
                msg = f"Sector overweight: {sector} at {pct}%"
                report.risk_warnings.append(msg)
                report.warnings.append(msg)

        return report
