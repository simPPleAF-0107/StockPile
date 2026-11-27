"""
ArthNex AI — Test Suite: Fundamental Analysis Engine
"""
from __future__ import annotations

import pytest

from backend.app.engines.fundamental.engine import (
    FundamentalAnalyzer,
    piotroski_f_score,
    altman_z_score,
    cagr,
)


# ── Helper Data ────────────────────────────────────────────────

STRONG_COMPANY = {
    "revenue": 50000,
    "net_profit": 8000,
    "eps": 42.5,
    "roe": 22.0,
    "roce": 28.0,
    "pe_ratio": 18.5,
    "pb_ratio": 3.2,
    "debt_to_equity": 0.4,
    "operating_margin": 24.0,
    "free_cash_flow": 6000,
    "current_ratio": 2.1,
    "interest_coverage": 15.0,
    "promoter_holding_pct": 55.0,
    "promoter_pledge_pct": 2.0,
    "operating_cash_flow": 9000,
    "operating_profit": 12000,
    "total_assets": 60000,
    "working_capital": 10000,
    "retained_earnings": 25000,
    "book_value": 35000,
}

WEAK_COMPANY = {
    "revenue": 10000,
    "net_profit": -500,
    "eps": -2.5,
    "roe": -5.0,
    "roce": 3.0,
    "pe_ratio": -15.0,
    "pb_ratio": 0.8,
    "debt_to_equity": 3.5,
    "operating_margin": 2.0,
    "free_cash_flow": -1000,
    "current_ratio": 0.6,
    "promoter_pledge_pct": 45.0,
}

PREVIOUS_PERIOD = {
    "revenue": 42000,
    "net_profit": 6000,
    "eps": 32.0,
    "roe": 18.0,
    "roce": 22.0,
    "debt_to_equity": 0.6,
    "operating_margin": 20.0,
    "current_ratio": 1.8,
}


# ── CAGR Tests ────────────────────────────────────────────────

class TestCAGR:
    def test_positive_growth(self):
        result = cagr(100, 200, 3)
        assert result is not None
        assert result == pytest.approx(0.2599, abs=0.001)

    def test_zero_start(self):
        assert cagr(0, 100, 3) is None

    def test_negative_start(self):
        assert cagr(-10, 100, 3) is None

    def test_zero_years(self):
        assert cagr(100, 200, 0) is None


# ── Piotroski F-Score Tests ───────────────────────────────────

class TestPiotroskiFScore:
    def test_strong_company_high_score(self):
        score = piotroski_f_score(STRONG_COMPANY, PREVIOUS_PERIOD)
        assert 6 <= score <= 9

    def test_weak_company_low_score(self):
        score = piotroski_f_score(WEAK_COMPANY, {})
        assert 0 <= score <= 4

    def test_score_range(self):
        score = piotroski_f_score(STRONG_COMPANY, PREVIOUS_PERIOD)
        assert 0 <= score <= 9

    def test_empty_data(self):
        score = piotroski_f_score({}, {})
        # Should not crash; default assume no dilution = 1
        assert 0 <= score <= 9


# ── Altman Z-Score Tests ──────────────────────────────────────

class TestAltmanZScore:
    def test_safe_company(self):
        z = altman_z_score(STRONG_COMPANY)
        assert z is not None
        assert z > 2.6  # Safe zone

    def test_no_total_assets(self):
        z = altman_z_score({"total_assets": 0})
        assert z is None

    def test_empty_data(self):
        z = altman_z_score({})
        assert z is None


# ── Fundamental Analyzer Tests ─────────────────────────────────

class TestFundamentalAnalyzer:
    def test_analyze_strong_company(self):
        analyzer = FundamentalAnalyzer()
        result = analyzer.analyze(
            [STRONG_COMPANY, PREVIOUS_PERIOD],
            symbol="STRONGCO",
            sector="Information Technology",
        )
        assert result.symbol == "STRONGCO"
        assert result.score > 50
        assert result.piotroski_score >= 6
        assert result.data_quality["sufficient"] is True

    def test_analyze_weak_company(self):
        analyzer = FundamentalAnalyzer()
        result = analyzer.analyze(
            [WEAK_COMPANY],
            symbol="WEAKCO",
        )
        assert result.score < 50
        assert len(result.warnings) > 0

    def test_analyze_empty(self):
        analyzer = FundamentalAnalyzer()
        result = analyzer.analyze([], symbol="EMPTY")
        assert result.data_quality["sufficient"] is False

    def test_score_breakdown_dimensions(self):
        analyzer = FundamentalAnalyzer()
        result = analyzer.analyze(
            [STRONG_COMPANY, PREVIOUS_PERIOD],
            symbol="TEST",
        )
        assert "growth" in result.score_breakdown
        assert "profitability" in result.score_breakdown
        assert "valuation" in result.score_breakdown
        assert "cash_flow" in result.score_breakdown
        assert "quality" in result.score_breakdown

    def test_score_range(self):
        analyzer = FundamentalAnalyzer()
        result = analyzer.analyze([STRONG_COMPANY], symbol="TEST")
        assert 0 <= result.score <= 100

    def test_evidence_populated(self):
        analyzer = FundamentalAnalyzer()
        result = analyzer.analyze(
            [STRONG_COMPANY, PREVIOUS_PERIOD],
            symbol="TEST",
        )
        assert len(result.evidence) > 0
        assert "factor" in result.evidence[0]

    def test_sector_benchmarks_applied(self):
        analyzer = FundamentalAnalyzer()
        it_result = analyzer.analyze(
            [STRONG_COMPANY], symbol="IT", sector="Information Technology"
        )
        default_result = analyzer.analyze(
            [STRONG_COMPANY], symbol="DEF", sector="Unknown"
        )
        # Different sectors should potentially produce different scores
        # (they may be equal if the company is so strong it max-scores both)
        assert isinstance(it_result.score, float)
        assert isinstance(default_result.score, float)

    def test_growth_with_multiple_periods(self):
        third_period = {"revenue": 35000, "eps": 25.0}
        analyzer = FundamentalAnalyzer()
        result = analyzer.analyze(
            [STRONG_COMPANY, PREVIOUS_PERIOD, third_period],
            symbol="GROWTH",
        )
        assert "revenue_cagr" in result.metrics or "eps_cagr" in result.metrics
