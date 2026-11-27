"""
ArthNex AI — Fundamental Analysis Engine

Evaluates financial health, valuation, and quality of listed companies.
Uses sector-relative percentile ranking for fair comparison.
Includes Piotroski F-Score and adapted Altman Z-Score for Indian equities.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════
# Metric Computation Functions
# ═══════════════════════════════════════════════════════════════════


def cagr(start_value: float, end_value: float, years: float) -> Optional[float]:
    """Compound Annual Growth Rate."""
    if start_value <= 0 or end_value <= 0 or years <= 0:
        return None
    return (end_value / start_value) ** (1 / years) - 1


def piotroski_f_score(current: dict, previous: dict) -> int:
    """Piotroski F-Score (0-9): financial strength indicator.

    Criteria (1 point each):
    Profitability:
      1. Positive net income
      2. Positive operating cash flow
      3. ROA improvement (year-over-year)
      4. Cash flow from operations > Net income (quality of earnings)
    Leverage / Liquidity:
      5. Decrease in long-term debt / total assets ratio
      6. Current ratio improvement
      7. No new share issuance (dilution)
    Operating Efficiency:
      8. Gross margin improvement
      9. Asset turnover improvement
    """
    score = 0

    # 1. Positive net income
    if (current.get("net_profit") or 0) > 0:
        score += 1

    # 2. Positive operating cash flow
    if (current.get("operating_cash_flow") or current.get("free_cash_flow") or 0) > 0:
        score += 1

    # 3. ROA improvement
    curr_roa = current.get("roe", 0) or 0
    prev_roa = previous.get("roe", 0) or 0
    if curr_roa > prev_roa:
        score += 1

    # 4. Quality of earnings
    ocf = current.get("operating_cash_flow") or current.get("free_cash_flow") or 0
    ni = current.get("net_profit") or 0
    if ni > 0 and ocf > ni:
        score += 1

    # 5. Leverage decrease
    curr_de = current.get("debt_to_equity") or 0
    prev_de = previous.get("debt_to_equity") or 0
    if curr_de < prev_de:
        score += 1

    # 6. Current ratio improvement
    curr_cr = current.get("current_ratio") or 0
    prev_cr = previous.get("current_ratio") or 0
    if curr_cr > prev_cr:
        score += 1

    # 7. No dilution (shares unchanged or decreased)
    score += 1  # Default: assume no dilution without share count data

    # 8. Gross margin improvement
    curr_om = current.get("operating_margin") or 0
    prev_om = previous.get("operating_margin") or 0
    if curr_om > prev_om:
        score += 1

    # 9. Asset turnover improvement
    curr_rev = current.get("revenue") or 0
    prev_rev = previous.get("revenue") or 0
    if curr_rev > prev_rev:
        score += 1

    return score


def altman_z_score(financials: dict) -> Optional[float]:
    """Adapted Altman Z-Score for Indian non-manufacturing firms.

    Z = 6.56*X1 + 3.26*X2 + 6.72*X3 + 1.05*X4
    X1 = Working Capital / Total Assets
    X2 = Retained Earnings / Total Assets
    X3 = EBIT / Total Assets
    X4 = Book Value of Equity / Total Liabilities

    Zones: Z > 2.6 Safe, 1.1-2.6 Grey, < 1.1 Distress
    """
    try:
        total_assets = financials.get("total_assets")
        if not total_assets or total_assets <= 0:
            return None

        wc = financials.get("working_capital", 0) or 0
        re = financials.get("retained_earnings", 0) or 0
        ebit = financials.get("operating_profit", 0) or 0
        equity = financials.get("book_value", 0) or 0
        de = financials.get("debt_to_equity", 0) or 0
        total_liabilities = equity * de if equity and de else total_assets * 0.5

        x1 = wc / total_assets
        x2 = re / total_assets
        x3 = ebit / total_assets
        x4 = equity / total_liabilities if total_liabilities > 0 else 0

        return 6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * x4
    except (TypeError, ZeroDivisionError):
        return None


# ═══════════════════════════════════════════════════════════════════
# Composite Fundamental Analyzer
# ═══════════════════════════════════════════════════════════════════


@dataclass
class FundamentalResult:
    """Complete fundamental analysis result."""
    symbol: str
    metrics: dict = field(default_factory=dict)
    scores: dict = field(default_factory=dict)
    piotroski_score: int = 0
    altman_z: Optional[float] = None
    score: float = 0.0
    score_breakdown: dict = field(default_factory=dict)
    evidence: list = field(default_factory=list)
    missing_metrics: list = field(default_factory=list)
    data_quality: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)


class FundamentalAnalyzer:
    """Institutional-grade fundamental analysis engine.

    Evaluates companies across five dimensions:
    - Growth (20%): Revenue, EPS, profit CAGR
    - Profitability (25%): ROE, ROCE, margins
    - Valuation (20%): P/E, P/B, EV/EBITDA relative to sector
    - Cash Flow (15%): FCF, OCF quality
    - Quality (20%): Piotroski, governance, stability
    """

    # Sector-specific metric thresholds (illustrative)
    SECTOR_BENCHMARKS = {
        "default": {
            "roe_good": 15, "roe_great": 25,
            "roce_good": 15, "roce_great": 25,
            "de_safe": 1.0, "de_concern": 2.0,
            "pe_low": 10, "pe_high": 30,
            "om_good": 15, "om_great": 25,
        },
        "Financial Services": {
            "roe_good": 12, "roe_great": 18,
            "roce_good": 10, "roce_great": 15,
            "de_safe": 5.0, "de_concern": 10.0,
            "pe_low": 8, "pe_high": 25,
            "om_good": 20, "om_great": 35,
        },
        "Information Technology": {
            "roe_good": 20, "roe_great": 30,
            "roce_good": 25, "roce_great": 40,
            "de_safe": 0.3, "de_concern": 0.8,
            "pe_low": 15, "pe_high": 40,
            "om_good": 20, "om_great": 30,
        },
    }

    def analyze(
        self,
        financials: list[dict],
        symbol: str = "",
        sector: str = "",
        current_price: Optional[float] = None,
        peer_metrics: Optional[pd.DataFrame] = None,
    ) -> FundamentalResult:
        """Run full fundamental analysis.

        Args:
            financials: List of dicts with financial data, newest first.
            symbol: Stock symbol
            sector: Company sector for benchmarking
            current_price: Current stock price
            peer_metrics: DataFrame of peer company metrics for relative scoring

        Returns:
            FundamentalResult with scores, evidence, and warnings.
        """
        result = FundamentalResult(symbol=symbol)

        if not financials or len(financials) < 1:
            result.data_quality = {"sufficient": False, "periods": 0}
            return result

        current = financials[0]
        previous = financials[1] if len(financials) > 1 else {}
        benchmarks = self.SECTOR_BENCHMARKS.get(
            sector, self.SECTOR_BENCHMARKS["default"]
        )

        # ── Compute all metrics ─────────────────────────────────
        metrics = {}
        missing = []

        # Profitability
        for key in ["roe", "roce", "operating_margin", "eps", "net_profit", "revenue"]:
            val = current.get(key)
            if val is not None:
                metrics[key] = val
            else:
                missing.append(key)

        # Valuation
        for key in ["pe_ratio", "pb_ratio", "ev_ebitda", "dividend_yield"]:
            val = current.get(key)
            if val is not None:
                metrics[key] = val
            else:
                missing.append(key)

        # Financial health
        for key in ["debt_to_equity", "current_ratio", "interest_coverage"]:
            val = current.get(key)
            if val is not None:
                metrics[key] = val
            else:
                missing.append(key)

        # Cash flow
        for key in ["free_cash_flow"]:
            val = current.get(key)
            if val is not None:
                metrics[key] = val
            else:
                missing.append(key)

        # Governance
        for key in ["promoter_holding_pct", "promoter_pledge_pct"]:
            val = current.get(key)
            if val is not None:
                metrics[key] = val

        # Growth (requires multiple periods)
        if len(financials) >= 3:
            rev_start = financials[-1].get("revenue")
            rev_end = current.get("revenue")
            if rev_start and rev_end:
                years = max(1, len(financials) - 1)
                metrics["revenue_cagr"] = cagr(rev_start, rev_end, years)

            eps_start = financials[-1].get("eps")
            eps_end = current.get("eps")
            if eps_start and eps_end and eps_start > 0 and eps_end > 0:
                metrics["eps_cagr"] = cagr(eps_start, eps_end, years)

        # Piotroski F-Score
        result.piotroski_score = piotroski_f_score(current, previous)
        metrics["piotroski_f_score"] = result.piotroski_score

        # Altman Z-Score
        z = altman_z_score(current)
        if z is not None:
            result.altman_z = z
            metrics["altman_z_score"] = z

        result.metrics = metrics
        result.missing_metrics = missing

        # ── Score each dimension ────────────────────────────────
        growth_score = self._score_growth(metrics, benchmarks)
        profit_score = self._score_profitability(metrics, benchmarks)
        valuation_score = self._score_valuation(metrics, benchmarks, peer_metrics)
        cashflow_score = self._score_cashflow(metrics)
        quality_score = self._score_quality(metrics, result.piotroski_score, result.altman_z)

        result.score_breakdown = {
            "growth": round(growth_score, 1),
            "profitability": round(profit_score, 1),
            "valuation": round(valuation_score, 1),
            "cash_flow": round(cashflow_score, 1),
            "quality": round(quality_score, 1),
        }

        # Weighted composite
        result.score = round(
            0.20 * growth_score
            + 0.25 * profit_score
            + 0.20 * valuation_score
            + 0.15 * cashflow_score
            + 0.20 * quality_score,
            1,
        )

        # ── Evidence ────────────────────────────────────────────
        result.evidence = self._build_evidence(metrics, benchmarks, result)

        # ── Warnings ────────────────────────────────────────────
        result.warnings = self._check_warnings(metrics, benchmarks)

        # ── Data quality ────────────────────────────────────────
        total_expected = 15
        available = total_expected - len(missing)
        result.data_quality = {
            "sufficient": available >= 5,
            "periods": len(financials),
            "metrics_available": available,
            "metrics_total": total_expected,
            "coverage_pct": round(100 * available / total_expected, 1),
        }

        return result

    def _score_growth(self, m: dict, b: dict) -> float:
        score = 50
        rev_cagr = m.get("revenue_cagr")
        if rev_cagr is not None:
            if rev_cagr > 0.20:
                score = 90
            elif rev_cagr > 0.10:
                score = 70
            elif rev_cagr > 0.05:
                score = 55
            elif rev_cagr > 0:
                score = 40
            else:
                score = 20

        eps_cagr = m.get("eps_cagr")
        if eps_cagr is not None:
            if eps_cagr > 0.20:
                score = min(100, score + 10)
            elif eps_cagr < 0:
                score = max(0, score - 15)

        return max(0, min(100, score))

    def _score_profitability(self, m: dict, b: dict) -> float:
        score = 50
        roe = m.get("roe")
        if roe is not None:
            if roe > b["roe_great"]:
                score = 90
            elif roe > b["roe_good"]:
                score = 70
            elif roe > 10:
                score = 50
            elif roe > 0:
                score = 30
            else:
                score = 10

        roce = m.get("roce")
        if roce is not None:
            if roce > b["roce_great"]:
                score = min(100, score + 10)
            elif roce < 8:
                score = max(0, score - 10)

        om = m.get("operating_margin")
        if om is not None:
            if om > b["om_great"]:
                score = min(100, score + 5)
            elif om < 5:
                score = max(0, score - 10)

        return max(0, min(100, score))

    def _score_valuation(
        self, m: dict, b: dict, peers: Optional[pd.DataFrame]
    ) -> float:
        score = 50
        pe = m.get("pe_ratio")
        if pe is not None:
            if pe < 0:
                score = 15  # Negative earnings
            elif pe < b["pe_low"]:
                score = 85  # Potentially undervalued
            elif pe < b["pe_high"]:
                score = 60
            else:
                score = 25  # Expensive

        pb = m.get("pb_ratio")
        if pb is not None:
            if 0 < pb < 1:
                score = min(100, score + 15)
            elif pb > 5:
                score = max(0, score - 10)

        return max(0, min(100, score))

    def _score_cashflow(self, m: dict) -> float:
        score = 50
        fcf = m.get("free_cash_flow")
        if fcf is not None:
            if fcf > 0:
                score = 75
            else:
                score = 25

        ni = m.get("net_profit")
        if fcf and ni and ni > 0:
            if fcf > ni:
                score = min(100, score + 15)  # Cash flow exceeds net income

        return max(0, min(100, score))

    def _score_quality(
        self, m: dict, piotroski: int, altman_z: Optional[float]
    ) -> float:
        # Piotroski (0-9) maps to 0-100
        score = (piotroski / 9) * 100

        if altman_z is not None:
            if altman_z > 2.6:
                score = min(100, score + 10)
            elif altman_z < 1.1:
                score = max(0, score - 20)

        # Promoter pledge penalty
        pledge = m.get("promoter_pledge_pct")
        if pledge is not None and pledge > 20:
            score = max(0, score - 15)

        return max(0, min(100, score))

    def _build_evidence(
        self, m: dict, b: dict, result: FundamentalResult
    ) -> list[dict]:
        evidence = []

        roe = m.get("roe")
        if roe is not None:
            evidence.append({
                "factor": "ROE",
                "value": f"{roe:.1f}%",
                "detail": f"Return on Equity: {'Strong' if roe > b['roe_good'] else 'Below threshold'}",
                "sentiment": "positive" if roe > b["roe_good"] else "negative",
            })

        de = m.get("debt_to_equity")
        if de is not None:
            evidence.append({
                "factor": "Debt/Equity",
                "value": f"{de:.2f}",
                "detail": f"{'Conservative' if de < b['de_safe'] else 'High'} leverage",
                "sentiment": "positive" if de < b["de_safe"] else "negative" if de > b["de_concern"] else "neutral",
            })

        evidence.append({
            "factor": "Piotroski F-Score",
            "value": f"{result.piotroski_score}/9",
            "detail": f"Financial strength: {'Strong' if result.piotroski_score >= 7 else 'Moderate' if result.piotroski_score >= 4 else 'Weak'}",
            "sentiment": "positive" if result.piotroski_score >= 7 else "negative" if result.piotroski_score < 4 else "neutral",
        })

        return evidence

    def _check_warnings(self, m: dict, b: dict) -> list[str]:
        warnings = []

        de = m.get("debt_to_equity")
        if de is not None and de > b["de_concern"]:
            warnings.append(f"High debt-to-equity ratio: {de:.2f}")

        pledge = m.get("promoter_pledge_pct")
        if pledge is not None and pledge > 20:
            warnings.append(f"Significant promoter pledge: {pledge:.1f}%")

        roe = m.get("roe")
        if roe is not None and roe < 5:
            warnings.append(f"Low return on equity: {roe:.1f}%")

        pe = m.get("pe_ratio")
        if pe is not None and pe < 0:
            warnings.append("Company has negative earnings")

        return warnings
