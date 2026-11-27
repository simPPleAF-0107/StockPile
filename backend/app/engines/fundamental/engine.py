"""
StockPile — Fundamental Analysis Engine

Evaluates financial health, valuation, and quality of listed companies.
Uses sector-relative benchmarks and optional peer percentile ranking.
Includes Piotroski F-Score (with explicit evaluable/proxy tracking) and
adapted Altman Z''-Score for non-financial Indian equities.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)

PIOTROSKI_CRITERIA = (
    "f1_net_income",
    "f2_operating_cash_flow",
    "f3_roa_improvement",
    "f4_accruals_quality",
    "f5_leverage_decrease",
    "f6_current_ratio_improvement",
    "f7_no_dilution",
    "f8_gross_margin_improvement",
    "f9_asset_turnover_improvement",
)

EXPECTED_METRICS = (
    "roe",
    "roce",
    "operating_margin",
    "eps",
    "net_profit",
    "revenue",
    "pe_ratio",
    "pb_ratio",
    "ev_ebitda",
    "dividend_yield",
    "debt_to_equity",
    "current_ratio",
    "interest_coverage",
    "free_cash_flow",
)

FINANCIAL_SECTOR_KEYWORDS = (
    "financial services",
    "banking",
    "bank",
    "nbfc",
    "insurance",
    "financials",
)


def _finite(val: Any) -> float | None:
    """Return float if finite non-boolean number, else None."""
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _is_financial_sector(sector: str) -> bool:
    s = (sector or "").strip().lower()
    return any(kw in s for kw in FINANCIAL_SECTOR_KEYWORDS)


def _to_date(val: Any) -> date | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, str):
        try:
            return datetime.fromisoformat(val).date()
        except ValueError:
            return None
    return None


# ═══════════════════════════════════════════════════════════════════
# Metric Computation Functions
# ═══════════════════════════════════════════════════════════════════


def cagr(start_value: float, end_value: float, years: float) -> float | None:
    """Compound Annual Growth Rate."""
    start = _finite(start_value)
    end = _finite(end_value)
    yrs = _finite(years)
    if start is None or end is None or yrs is None:
        return None
    if start <= 0 or end <= 0 or yrs <= 0:
        return None
    return float((end / start) ** (1.0 / yrs) - 1.0)


@dataclass
class PiotroskiResult:
    """Detailed Piotroski F-Score evaluation distinguishing 0/9 from missing data."""

    raw_score: int = 0
    evaluable_criteria: int = 0
    criteria: dict[str, bool | None] = field(default_factory=dict)
    missing_criteria: list[str] = field(default_factory=list)
    proxies_used: dict[str, str] = field(default_factory=dict)
    normalized_score_0_100: float | None = None
    insufficient_evidence: bool = True


def piotroski_f_score_detailed(current: dict, previous: dict) -> PiotroskiResult:
    """Compute Piotroski F-Score (0-9) with explicit coverage and proxy tracking.

    Missing values never coerce to 0 and never receive unconditional bonuses.
    """
    curr = current or {}
    prev = previous or {}
    criteria: dict[str, bool | None] = {}
    proxies_used: dict[str, str] = {}

    # 1. Positive net income
    ni_curr = _finite(curr.get("net_profit"))
    criteria["f1_net_income"] = (ni_curr > 0) if ni_curr is not None else None

    # 2. Positive operating cash flow (disclose free_cash_flow proxy if OCF absent)
    ocf_curr = _finite(curr.get("operating_cash_flow"))
    if ocf_curr is not None:
        criteria["f2_operating_cash_flow"] = ocf_curr > 0
    else:
        fcf_curr = _finite(curr.get("free_cash_flow"))
        if fcf_curr is not None:
            proxies_used["f2_operating_cash_flow"] = "free_cash_flow"
            criteria["f2_operating_cash_flow"] = fcf_curr > 0
        else:
            criteria["f2_operating_cash_flow"] = None

    # 3. ROA improvement (exact ROA or net_profit/total_assets; disclosed ROE proxy)
    curr_roa = _finite(curr.get("roa"))
    prev_roa = _finite(prev.get("roa"))
    if curr_roa is None or prev_roa is None:
        ta_curr = _finite(curr.get("total_assets"))
        ta_prev = _finite(prev.get("total_assets"))
        ni_prev = _finite(prev.get("net_profit"))
        if (
            ni_curr is not None
            and ni_prev is not None
            and ta_curr is not None
            and ta_prev is not None
            and ta_curr > 0
            and ta_prev > 0
        ):
            curr_roa = ni_curr / ta_curr
            prev_roa = ni_prev / ta_prev

    if curr_roa is not None and prev_roa is not None:
        criteria["f3_roa_improvement"] = curr_roa > prev_roa
    else:
        roe_curr = _finite(curr.get("roe"))
        roe_prev = _finite(prev.get("roe"))
        if roe_curr is not None and roe_prev is not None:
            proxies_used["f3_roa_improvement"] = "roe"
            criteria["f3_roa_improvement"] = roe_curr > roe_prev
        else:
            criteria["f3_roa_improvement"] = None

    # 4. Quality of earnings (OCF > Net Income)
    ocf4 = ocf_curr
    if ocf4 is None:
        fcf4 = _finite(curr.get("free_cash_flow"))
        if fcf4 is not None:
            proxies_used["f4_accruals_quality"] = "free_cash_flow"
            ocf4 = fcf4
    if ocf4 is not None and ni_curr is not None:
        criteria["f4_accruals_quality"] = ocf4 > ni_curr
    else:
        criteria["f4_accruals_quality"] = None

    # 5. Leverage decrease (LT debt / total assets; disclosed D/E proxy)
    curr_lev = _finite(curr.get("lt_debt_to_assets"))
    prev_lev = _finite(prev.get("lt_debt_to_assets"))
    if curr_lev is None or prev_lev is None:
        ltd_curr = _finite(curr.get("long_term_debt"))
        ltd_prev = _finite(prev.get("long_term_debt"))
        ta_curr = _finite(curr.get("total_assets"))
        ta_prev = _finite(prev.get("total_assets"))
        if (
            ltd_curr is not None
            and ltd_prev is not None
            and ta_curr is not None
            and ta_prev is not None
            and ta_curr > 0
            and ta_prev > 0
        ):
            curr_lev = ltd_curr / ta_curr
            prev_lev = ltd_prev / ta_prev

    if curr_lev is not None and prev_lev is not None:
        criteria["f5_leverage_decrease"] = curr_lev < prev_lev
    else:
        de_curr = _finite(curr.get("debt_to_equity"))
        de_prev = _finite(prev.get("debt_to_equity"))
        if de_curr is not None and de_prev is not None:
            proxies_used["f5_leverage_decrease"] = "debt_to_equity"
            criteria["f5_leverage_decrease"] = de_curr < de_prev
        else:
            criteria["f5_leverage_decrease"] = None

    # 6. Current ratio improvement
    cr_curr = _finite(curr.get("current_ratio"))
    cr_prev = _finite(prev.get("current_ratio"))
    if cr_curr is not None and cr_prev is not None:
        criteria["f6_current_ratio_improvement"] = cr_curr > cr_prev
    else:
        criteria["f6_current_ratio_improvement"] = None

    # 7. No dilution (requires explicit share count or issuance flag)
    sh_curr = _finite(curr.get("shares_outstanding")) or _finite(curr.get("weighted_avg_shares"))
    sh_prev = _finite(prev.get("shares_outstanding")) or _finite(prev.get("weighted_avg_shares"))
    raw_issued = curr.get("new_shares_issued")
    if sh_curr is not None and sh_prev is not None and sh_curr > 0 and sh_prev > 0:
        criteria["f7_no_dilution"] = sh_curr <= sh_prev
    elif isinstance(raw_issued, bool):
        criteria["f7_no_dilution"] = not raw_issued
    elif raw_issued is not None:
        issued = _finite(raw_issued)
        criteria["f7_no_dilution"] = (issued <= 0) if issued is not None else None
    else:
        criteria["f7_no_dilution"] = None

    # 8. Gross margin improvement (exact gross_margin or gross_profit/revenue; disclosed OM proxy)
    gm_curr = _finite(curr.get("gross_margin"))
    gm_prev = _finite(prev.get("gross_margin"))
    if gm_curr is None or gm_prev is None:
        gp_curr = _finite(curr.get("gross_profit"))
        gp_prev = _finite(prev.get("gross_profit"))
        rev_curr = _finite(curr.get("revenue"))
        rev_prev = _finite(prev.get("revenue"))
        if (
            gp_curr is not None
            and gp_prev is not None
            and rev_curr is not None
            and rev_prev is not None
            and rev_curr > 0
            and rev_prev > 0
        ):
            gm_curr = (gp_curr / rev_curr) * 100.0
            gm_prev = (gp_prev / rev_prev) * 100.0

    if gm_curr is not None and gm_prev is not None:
        criteria["f8_gross_margin_improvement"] = gm_curr > gm_prev
    else:
        om_curr = _finite(curr.get("operating_margin"))
        om_prev = _finite(prev.get("operating_margin"))
        if om_curr is not None and om_prev is not None:
            proxies_used["f8_gross_margin_improvement"] = "operating_margin"
            criteria["f8_gross_margin_improvement"] = om_curr > om_prev
        else:
            criteria["f8_gross_margin_improvement"] = None

    # 9. Asset turnover improvement (strictly revenue / total_assets; never raw revenue alone)
    at_curr = _finite(curr.get("asset_turnover"))
    at_prev = _finite(prev.get("asset_turnover"))
    if at_curr is None or at_prev is None:
        rev_curr = _finite(curr.get("revenue"))
        rev_prev = _finite(prev.get("revenue"))
        ta_curr = _finite(curr.get("total_assets"))
        ta_prev = _finite(prev.get("total_assets"))
        if (
            rev_curr is not None
            and rev_prev is not None
            and ta_curr is not None
            and ta_prev is not None
            and ta_curr > 0
            and ta_prev > 0
        ):
            at_curr = rev_curr / ta_curr
            at_prev = rev_prev / ta_prev

    if at_curr is not None and at_prev is not None:
        criteria["f9_asset_turnover_improvement"] = at_curr > at_prev
    else:
        criteria["f9_asset_turnover_improvement"] = None

    evaluable = sum(1 for v in criteria.values() if v is not None)
    raw_score = sum(1 for v in criteria.values() if v is True)
    missing = [k for k in PIOTROSKI_CRITERIA if criteria.get(k) is None]
    insufficient = evaluable < 5
    normalized = None if insufficient else round((raw_score / evaluable) * 100.0, 2)

    return PiotroskiResult(
        raw_score=raw_score,
        evaluable_criteria=evaluable,
        criteria=criteria,
        missing_criteria=missing,
        proxies_used=proxies_used,
        normalized_score_0_100=normalized,
        insufficient_evidence=insufficient,
    )


def piotroski_f_score(current: dict, previous: dict) -> int:
    """Backward-compatible integer Piotroski F-Score (0-9).

    Use `piotroski_f_score_detailed` to inspect evaluable criteria and proxies.
    """
    return piotroski_f_score_detailed(current, previous).raw_score


def altman_z_score(financials: dict, sector: str = "") -> float | None:
    """Adapted Altman Z''-Score for Indian non-financial firms.

    Z'' = 6.56*X1 + 3.26*X2 + 6.72*X3 + 1.05*X4
    X1 = Working Capital / Total Assets
    X2 = Retained Earnings / Total Assets
    X3 = EBIT / Total Assets
    X4 = Book Value of Equity / Total Liabilities

    Zones: Z > 2.6 Safe, 1.1-2.6 Grey, < 1.1 Distress.
    Returns None for Financial Services or when core balance-sheet inputs are missing.
    """
    if _is_financial_sector(sector) or not financials:
        return None

    total_assets = _finite(financials.get("total_assets"))
    if total_assets is None or total_assets <= 0:
        return None

    wc = _finite(financials.get("working_capital"))
    if wc is None:
        ca = _finite(financials.get("current_assets"))
        cl = _finite(financials.get("current_liabilities"))
        if ca is not None and cl is not None:
            wc = ca - cl

    re = _finite(financials.get("retained_earnings"))
    ebit = _finite(financials.get("operating_profit"))
    if ebit is None:
        ebit = _finite(financials.get("ebit"))

    equity = _finite(financials.get("total_equity"))
    if equity is None:
        equity = _finite(financials.get("book_value"))

    if wc is None or re is None or ebit is None or equity is None:
        return None

    total_liabilities = _finite(financials.get("total_liabilities"))
    if total_liabilities is None:
        inferred = total_assets - equity
        if inferred > 0:
            total_liabilities = inferred
    if total_liabilities is None or total_liabilities <= 0:
        return None

    x1 = wc / total_assets
    x2 = re / total_assets
    x3 = ebit / total_assets
    x4 = equity / total_liabilities

    return float(6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * x4)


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
    altman_z: float | None = None
    score: float = 0.0
    score_breakdown: dict = field(default_factory=dict)
    evidence: list = field(default_factory=list)
    missing_metrics: list = field(default_factory=list)
    data_quality: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)
    piotroski_detail: PiotroskiResult | None = None
    data_coverage: float = 0.0
    insufficient_evidence: bool = False
    missing_fields: list[str] = field(default_factory=list)
    data_timestamp: str | None = None
    methodology_version: str = "fundamental-v1.0"


class FundamentalAnalyzer:
    """Institutional-grade fundamental analysis engine.

    Evaluates companies across five dimensions:
    - Growth (20%): Revenue, EPS CAGR
    - Profitability (25%): ROE, ROCE, margins
    - Valuation (20%): P/E, P/B, EV/EBITDA relative to sector or peers
    - Cash Flow (15%): FCF, OCF quality
    - Quality (20%): Piotroski, Altman Z'', promoter pledge governance
    """

    DIMENSION_WEIGHTS = {
        "growth": 0.20,
        "profitability": 0.25,
        "valuation": 0.20,
        "cash_flow": 0.15,
        "quality": 0.20,
    }

    SECTOR_BENCHMARKS = {
        "default": {
            "roe_good": 15,
            "roe_great": 25,
            "roce_good": 15,
            "roce_great": 25,
            "de_safe": 1.0,
            "de_concern": 2.0,
            "pe_low": 10,
            "pe_high": 30,
            "om_good": 15,
            "om_great": 25,
        },
        "Financial Services": {
            "roe_good": 12,
            "roe_great": 18,
            "roce_good": 10,
            "roce_great": 15,
            "de_safe": 5.0,
            "de_concern": 10.0,
            "pe_low": 8,
            "pe_high": 25,
            "om_good": 20,
            "om_great": 35,
        },
        "Information Technology": {
            "roe_good": 20,
            "roe_great": 30,
            "roce_good": 25,
            "roce_great": 40,
            "de_safe": 0.3,
            "de_concern": 0.8,
            "pe_low": 15,
            "pe_high": 40,
            "om_good": 20,
            "om_great": 30,
        },
    }

    def analyze(
        self,
        financials: list[dict],
        symbol: str = "",
        sector: str = "",
        current_price: float | None = None,
        peer_metrics: pd.DataFrame | None = None,
    ) -> FundamentalResult:
        """Run full fundamental analysis.

        Args:
            financials: List of dicts with financial data (annual preferred, newest first).
            symbol: Stock symbol
            sector: Company sector for benchmarking
            current_price: Current stock price
            peer_metrics: DataFrame of peer company metrics for relative scoring

        Returns:
            FundamentalResult with scores, evidence, and warnings.
        """
        result = FundamentalResult(symbol=symbol)

        if not financials or len(financials) < 1:
            result.insufficient_evidence = True
            result.missing_metrics = list(EXPECTED_METRICS)
            result.missing_fields = list(EXPECTED_METRICS)
            result.data_coverage = 0.0
            result.data_quality = {
                "sufficient": False,
                "periods": 0,
                "metrics_available": 0,
                "metrics_total": len(EXPECTED_METRICS),
                "coverage_pct": 0.0,
            }
            result.warnings.append("Insufficient fundamental data: 0 periods supplied")
            return result

        ordered, prep_warnings = self._prepare_periods(financials)
        result.warnings.extend(prep_warnings)

        current = ordered[0]
        previous = ordered[1] if len(ordered) > 1 else {}
        benchmarks = self.SECTOR_BENCHMARKS.get(sector, self.SECTOR_BENCHMARKS["default"])

        pub_ts = current.get("published_at") or current.get("period_end_date")
        if pub_ts is not None:
            result.data_timestamp = str(pub_ts)

        # ── Extract snapshot metrics ──────────────────────────────
        metrics: dict[str, Any] = {}
        missing: list[str] = []

        for key in EXPECTED_METRICS:
            val = _finite(current.get(key))
            if val is not None:
                metrics[key] = val
            else:
                missing.append(key)

        for key in ("promoter_holding_pct", "promoter_pledge_pct", "operating_cash_flow"):
            val = _finite(current.get(key))
            if val is not None:
                metrics[key] = val

        # ── Multi-period growth (initialize years unconditionally) ─
        years, span_warnings = self._resolve_growth_span(ordered)
        result.warnings.extend(span_warnings)
        if years is not None and years >= 1.0:
            rev_start = _finite(ordered[-1].get("revenue"))
            rev_end = _finite(current.get("revenue"))
            if rev_start is not None and rev_end is not None:
                rev_cagr = cagr(rev_start, rev_end, years)
                if rev_cagr is not None:
                    metrics["revenue_cagr"] = rev_cagr

            eps_start = _finite(ordered[-1].get("eps"))
            eps_end = _finite(current.get("eps"))
            if eps_start is not None and eps_end is not None:
                eps_cagr = cagr(eps_start, eps_end, years)
                if eps_cagr is not None:
                    metrics["eps_cagr"] = eps_cagr

        # ── Piotroski F-Score ────────────────────────────────────
        p_detail = piotroski_f_score_detailed(current, previous)
        result.piotroski_detail = p_detail
        result.piotroski_score = p_detail.raw_score
        metrics["piotroski_f_score"] = p_detail.raw_score

        if p_detail.proxies_used:
            proxy_desc = ", ".join(f"{k}->{v}" for k, v in sorted(p_detail.proxies_used.items()))
            result.warnings.append(f"Piotroski proxies used: {proxy_desc}")
        if p_detail.insufficient_evidence:
            result.warnings.append(
                f"Piotroski partial coverage: only {p_detail.evaluable_criteria}/9 criteria evaluable"
            )

        # ── Altman Z''-Score ─────────────────────────────────────
        if _is_financial_sector(sector):
            result.warnings.append("Altman Z-Score excluded for Financial Services sector")
        else:
            z = altman_z_score(current, sector=sector)
            if z is not None:
                result.altman_z = z
                metrics["altman_z_score"] = z

        result.metrics = metrics
        result.missing_metrics = missing
        result.missing_fields = list(missing)

        # ── Score each dimension (None when missing evidence) ────
        growth_score = self._score_growth(metrics)
        profit_score = self._score_profitability(metrics, benchmarks)
        valuation_score = self._score_valuation(metrics, benchmarks, peer_metrics)
        cashflow_score = self._score_cashflow(metrics)
        quality_score = self._score_quality(metrics, p_detail, result.altman_z)

        breakdown: dict[str, float | None] = {
            "growth": round(growth_score, 1) if growth_score is not None else None,
            "profitability": round(profit_score, 1) if profit_score is not None else None,
            "valuation": round(valuation_score, 1) if valuation_score is not None else None,
            "cash_flow": round(cashflow_score, 1) if cashflow_score is not None else None,
            "quality": round(quality_score, 1) if quality_score is not None else None,
        }
        result.score_breakdown = breakdown
        result.scores = {k: v for k, v in breakdown.items()}

        # ── Data quality & coverage ──────────────────────────────
        total_expected = len(EXPECTED_METRICS)
        available = total_expected - len(missing)
        coverage = available / total_expected
        result.data_coverage = round(coverage, 4)

        active_dims = {k: v for k, v in breakdown.items() if v is not None}
        active_weight = sum(self.DIMENSION_WEIGHTS[k] for k in active_dims)
        sufficient = available >= 5 and active_weight >= 0.40

        result.data_quality = {
            "sufficient": sufficient,
            "periods": len(ordered),
            "metrics_available": available,
            "metrics_total": total_expected,
            "coverage_pct": round(100.0 * coverage, 1),
            "active_dimension_weight": round(active_weight, 2),
            "piotroski_evaluable": p_detail.evaluable_criteria,
            "piotroski_proxies": dict(p_detail.proxies_used),
        }

        if not sufficient or active_weight <= 0:
            result.insufficient_evidence = True
            result.score = 0.0
            result.warnings.append(
                f"Insufficient fundamental evidence ({available}/{total_expected} metrics, "
                f"active dimension weight={active_weight:.2f})"
            )
        else:
            weighted_sum = sum(
                (self.DIMENSION_WEIGHTS[k] / active_weight) * v
                for k, v in active_dims.items()
            )
            result.score = round(float(weighted_sum), 1)
            result.insufficient_evidence = False

        # ── Evidence & Warnings ──────────────────────────────────
        result.evidence = self._build_evidence(metrics, benchmarks, result)
        result.warnings.extend(self._check_warnings(metrics, benchmarks))

        return result

    @staticmethod
    def _prepare_periods(financials: list[dict]) -> tuple[list[dict], list[str]]:
        warnings: list[str] = []
        annual = [f for f in financials if f.get("fiscal_quarter") is None]
        if annual and len(annual) < len(financials):
            warnings.append("Mixed quarterly/annual periods detected; using annual statements only")
            records = annual
        else:
            records = list(financials)

        def _sort_key(item: dict) -> tuple[int, str, int]:
            dt = _to_date(item.get("period_end_date"))
            fy = _finite(item.get("fiscal_year"))
            fy_int = int(fy) if fy is not None else 0
            if dt is not None:
                return (2, dt.isoformat(), fy_int)
            if fy is not None:
                return (1, "", fy_int)
            return (0, "", 0)

        if any(_to_date(r.get("period_end_date")) is not None or r.get("fiscal_year") is not None for r in records):
            records = sorted(records, key=_sort_key, reverse=True)
        return records, warnings

    @staticmethod
    def _resolve_growth_span(ordered: list[dict]) -> tuple[float | None, list[str]]:
        if len(ordered) < 2:
            return None, []
        newest, oldest = ordered[0], ordered[-1]
        d_end = _to_date(newest.get("period_end_date"))
        d_start = _to_date(oldest.get("period_end_date"))
        if d_end is not None and d_start is not None:
            years = (d_end - d_start).days / 365.25
            if years < 1.0:
                return None, ["Period span under 1 year; skipping CAGR annualization"]
            return years, []

        fy_end = _finite(newest.get("fiscal_year"))
        fy_start = _finite(oldest.get("fiscal_year"))
        if fy_end is not None and fy_start is not None:
            years = fy_end - fy_start
            if years < 1.0:
                return None, ["Fiscal year span under 1 year; skipping CAGR"]
            return years, []

        if len(ordered) >= 3:
            return float(len(ordered) - 1), [
                "No period dates provided; assuming consecutive annual periods for CAGR"
            ]
        return None, []

    def _score_growth(self, m: dict) -> float | None:
        rev_cagr = m.get("revenue_cagr")
        eps_cagr = m.get("eps_cagr")
        if rev_cagr is None and eps_cagr is None:
            return None

        subscores: list[tuple[float, float]] = []
        if rev_cagr is not None:
            if rev_cagr > 0.20:
                s_rev = 90.0
            elif rev_cagr > 0.10:
                s_rev = 70.0
            elif rev_cagr > 0.05:
                s_rev = 55.0
            elif rev_cagr > 0:
                s_rev = 40.0
            else:
                s_rev = 20.0
            subscores.append((0.6, s_rev))

        if eps_cagr is not None:
            if eps_cagr > 0.20:
                s_eps = 95.0
            elif eps_cagr > 0.10:
                s_eps = 75.0
            elif eps_cagr > 0:
                s_eps = 55.0
            else:
                s_eps = 20.0
            subscores.append((0.4, s_eps))

        w_sum = sum(w for w, _ in subscores)
        score = sum((w / w_sum) * s for w, s in subscores)
        return max(0.0, min(100.0, score))

    def _score_profitability(self, m: dict, b: dict) -> float | None:
        roe = m.get("roe")
        roce = m.get("roce")
        om = m.get("operating_margin")
        if roe is None and roce is None and om is None:
            return None

        subscores: list[tuple[float, float]] = []
        if roe is not None:
            if roe > b["roe_great"]:
                s_roe = 95.0
            elif roe > b["roe_good"]:
                s_roe = 75.0
            elif roe > 10:
                s_roe = 55.0
            elif roe > 0:
                s_roe = 30.0
            else:
                s_roe = 10.0
            subscores.append((0.45, s_roe))

        if roce is not None:
            if roce > b["roce_great"]:
                s_roce = 95.0
            elif roce > b["roce_good"]:
                s_roce = 75.0
            elif roce >= 8:
                s_roce = 50.0
            else:
                s_roce = 20.0
            subscores.append((0.35, s_roce))

        if om is not None:
            if om > b["om_great"]:
                s_om = 90.0
            elif om > b["om_good"]:
                s_om = 70.0
            elif om >= 5:
                s_om = 45.0
            else:
                s_om = 20.0
            subscores.append((0.20, s_om))

        w_sum = sum(w for w, _ in subscores)
        score = sum((w / w_sum) * s for w, s in subscores)
        return max(0.0, min(100.0, score))

    def _score_valuation(
        self, m: dict, b: dict, peers: pd.DataFrame | None
    ) -> float | None:
        pe = m.get("pe_ratio")
        pb = m.get("pb_ratio")
        ev = m.get("ev_ebitda")
        if pe is None and pb is None and ev is None:
            return None

        subscores: list[tuple[float, float]] = []

        def _benchmark_pe(val: float) -> float:
            if val <= 0:
                return 15.0
            if val < b["pe_low"]:
                return 85.0
            if val < b["pe_high"]:
                return 60.0
            return 25.0

        def _benchmark_pb(val: float) -> float:
            if val <= 0:
                return 15.0
            if val < 1.0:
                return 90.0
            if val <= 3.0:
                return 65.0
            if val <= 5.0:
                return 45.0
            return 25.0

        def _benchmark_ev(val: float) -> float:
            if val <= 0:
                return 15.0
            if val < 10.0:
                return 85.0
            if val <= 20.0:
                return 55.0
            return 25.0

        bench_fn = {"pe_ratio": _benchmark_pe, "pb_ratio": _benchmark_pb, "ev_ebitda": _benchmark_ev}

        for key, weight in (("pe_ratio", 0.50), ("pb_ratio", 0.25), ("ev_ebitda", 0.25)):
            val = m.get(key)
            if val is None:
                continue
            scored_by_peer = False
            if peers is not None and not peers.empty and key in peers.columns:
                peer_vals = pd.to_numeric(peers[key], errors="coerce")
                valid_peers = peer_vals[(peer_vals.notna()) & (peer_vals > 0)]
                if len(valid_peers) >= 3:
                    if val <= 0:
                        subscores.append((weight, 15.0))
                    else:
                        pct_higher = float((valid_peers >= val).mean())
                        subscores.append((weight, max(5.0, min(95.0, pct_higher * 100.0))))
                    scored_by_peer = True
            if not scored_by_peer:
                subscores.append((weight, bench_fn[key](val)))

        w_sum = sum(w for w, _ in subscores)
        score = sum((w / w_sum) * s for w, s in subscores)
        return max(0.0, min(100.0, score))

    def _score_cashflow(self, m: dict) -> float | None:
        fcf = m.get("free_cash_flow")
        ocf = m.get("operating_cash_flow")
        cf = fcf if fcf is not None else ocf
        if cf is None:
            return None

        score = 75.0 if cf > 0 else 25.0
        ni = m.get("net_profit")
        if ni is not None and ni > 0:
            if cf > ni:
                score = min(100.0, score + 15.0)
            elif cf < 0:
                score = max(0.0, score - 10.0)
        return max(0.0, min(100.0, score))

    def _score_quality(
        self,
        m: dict,
        piotroski: PiotroskiResult,
        altman_z: float | None,
    ) -> float | None:
        pledge = m.get("promoter_pledge_pct")
        has_piotroski = piotroski.evaluable_criteria >= 3
        if not has_piotroski and altman_z is None and pledge is None:
            return None

        if has_piotroski:
            score = (piotroski.raw_score / piotroski.evaluable_criteria) * 100.0
        elif altman_z is not None:
            score = 80.0 if altman_z > 2.6 else 55.0 if altman_z >= 1.1 else 20.0
        else:
            score = 50.0

        if has_piotroski and altman_z is not None:
            if altman_z > 2.6:
                score = min(100.0, score + 10.0)
            elif altman_z < 1.1:
                score = max(0.0, score - 20.0)

        if pledge is not None and pledge > 20:
            score = max(0.0, score - 15.0)

        return max(0.0, min(100.0, score))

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
                "sentiment": (
                    "positive"
                    if de < b["de_safe"]
                    else "negative"
                    if de > b["de_concern"]
                    else "neutral"
                ),
            })

        p_detail = result.piotroski_detail
        if p_detail is not None and p_detail.evaluable_criteria > 0:
            ratio = p_detail.raw_score / p_detail.evaluable_criteria
            label = "Strong" if ratio >= 7 / 9 else "Moderate" if ratio >= 4 / 9 else "Weak"
            evidence.append({
                "factor": "Piotroski F-Score",
                "value": f"{p_detail.raw_score}/{p_detail.evaluable_criteria} evaluable",
                "detail": f"Financial strength: {label}",
                "sentiment": "positive" if ratio >= 7 / 9 else "negative" if ratio < 4 / 9 else "neutral",
            })
        else:
            evidence.append({
                "factor": "Piotroski F-Score",
                "value": "Unavailable (0/9 evaluable)",
                "detail": "Insufficient accounting statements to evaluate Piotroski criteria",
                "sentiment": "neutral",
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
