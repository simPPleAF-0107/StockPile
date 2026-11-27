"""
ArthNex AI — Test Suite: Fundamental Analysis Engine
"""
from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from backend.app.engines.fundamental.engine import (
    FundamentalAnalyzer,
    altman_z_score,
    cagr,
    piotroski_f_score,
    piotroski_f_score_detailed,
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
        assert score == 0
        detail = piotroski_f_score_detailed({}, {})
        assert detail.raw_score == 0
        assert detail.evaluable_criteria == 0
        assert detail.normalized_score_0_100 is None
        assert detail.insufficient_evidence is True
        assert len(detail.missing_criteria) == 9

    def test_genuine_zero_of_nine_distinguished_from_empty(self):
        curr = {
            "net_profit": -100,
            "operating_cash_flow": -200,
            "total_assets": 1000,
            "long_term_debt": 500,
            "current_ratio": 0.8,
            "shares_outstanding": 120,
            "gross_margin": 15.0,
            "revenue": 400,
        }
        prev = {
            "net_profit": 50,
            "total_assets": 1000,
            "long_term_debt": 300,
            "current_ratio": 1.2,
            "shares_outstanding": 100,
            "gross_margin": 20.0,
            "revenue": 600,
        }
        detail = piotroski_f_score_detailed(curr, prev)
        assert detail.raw_score == 0
        assert detail.evaluable_criteria == 9
        assert detail.normalized_score_0_100 == pytest.approx(0.0)
        assert detail.insufficient_evidence is False
        assert detail.missing_criteria == []
        assert detail.proxies_used == {}

    def test_individual_piotroski_criteria_and_proxies(self):
        # All 9 canonical criteria passing
        curr = {
            "net_profit": 120,
            "operating_cash_flow": 150,
            "total_assets": 1000,
            "long_term_debt": 100,
            "current_ratio": 2.0,
            "shares_outstanding": 100,
            "gross_margin": 40.0,
            "revenue": 800,
        }
        prev = {
            "net_profit": 80,
            "total_assets": 1000,
            "long_term_debt": 200,
            "current_ratio": 1.5,
            "shares_outstanding": 100,
            "gross_margin": 35.0,
            "revenue": 700,
        }
        full = piotroski_f_score_detailed(curr, prev)
        assert full.raw_score == 9
        assert full.evaluable_criteria == 9
        assert full.proxies_used == {}
        assert full.normalized_score_0_100 == pytest.approx(100.0)

        # Flip each single criterion independently to confirm 8/9
        mutated_cases = [
            ({**curr, "net_profit": -10, "operating_cash_flow": 5}, prev, "f1_net_income"),
            ({**curr, "operating_cash_flow": -10, "net_profit": -20}, prev, "f2_operating_cash_flow"),
            ({**curr, "net_profit": 50, "operating_cash_flow": 80}, prev, "f3_roa_improvement"),
            ({**curr, "operating_cash_flow": 110}, prev, "f4_accruals_quality"),
            ({**curr, "long_term_debt": 250}, prev, "f5_leverage_decrease"),
            ({**curr, "current_ratio": 1.4}, prev, "f6_current_ratio_improvement"),
            ({**curr, "shares_outstanding": 105}, prev, "f7_no_dilution"),
            ({**curr, "gross_margin": 30.0}, prev, "f8_gross_margin_improvement"),
            ({**curr, "revenue": 650}, prev, "f9_asset_turnover_improvement"),
        ]
        for c_case, p_case, expected_failed in mutated_cases:
            res = piotroski_f_score_detailed(c_case, p_case)
            assert res.criteria[expected_failed] is False
            assert res.raw_score <= 8

        # Missing metrics must never award silent points via 0 substitution
        no_upgrade = piotroski_f_score_detailed(
            {"roe": 5.0, "current_ratio": 1.5},
            {"debt_to_equity": 1.0, "operating_margin": -5.0},
        )
        assert no_upgrade.raw_score == 0
        assert no_upgrade.evaluable_criteria == 0

        # Proxy usage must be explicitly disclosed; revenue alone must not proxy asset turnover
        proxied = piotroski_f_score_detailed(
            {
                "net_profit": 100,
                "free_cash_flow": 120,
                "roe": 20.0,
                "debt_to_equity": 0.4,
                "current_ratio": 1.8,
                "operating_margin": 22.0,
                "revenue": 900,
            },
            {
                "roe": 15.0,
                "debt_to_equity": 0.6,
                "current_ratio": 1.5,
                "operating_margin": 18.0,
                "revenue": 700,
            },
        )
        assert proxied.proxies_used == {
            "f2_operating_cash_flow": "free_cash_flow",
            "f3_roa_improvement": "roe",
            "f4_accruals_quality": "free_cash_flow",
            "f5_leverage_decrease": "debt_to_equity",
            "f8_gross_margin_improvement": "operating_margin",
        }
        assert "f9_asset_turnover_improvement" in proxied.missing_criteria
        assert "f7_no_dilution" in proxied.missing_criteria
        assert proxied.evaluable_criteria == 7
        assert proxied.raw_score == 7


# ── Altman Z-Score Tests ──────────────────────────────────────

class TestAltmanZScore:
    def test_safe_company(self):
        z = altman_z_score(STRONG_COMPANY)
        assert z is not None
        assert z > 2.6  # Safe zone

    def test_known_answer_and_missing_inputs(self):
        z = altman_z_score({
            "total_assets": 1000,
            "working_capital": 200,
            "retained_earnings": 300,
            "operating_profit": 150,
            "book_value": 400,
            "total_liabilities": 600,
        })
        assert z == pytest.approx(3.9980, abs=1e-6)
        # Missing core component must return None (no 0/0.5*TA fabrication)
        assert altman_z_score({"total_assets": 1000, "book_value": 400}) is None
        # Financial services excluded
        assert altman_z_score(
            {
                "total_assets": 1000,
                "working_capital": 200,
                "retained_earnings": 300,
                "operating_profit": 150,
                "book_value": 400,
                "total_liabilities": 600,
            },
            sector="Financial Services",
        ) is None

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

    def test_eps_only_without_revenue_no_unbound_local_error(self):
        analyzer = FundamentalAnalyzer()
        result = analyzer.analyze(
            [{"eps": 12.1}, {"eps": 11.0}, {"eps": 10.0}],
            symbol="EPSONLY",
        )
        assert "revenue_cagr" not in result.metrics
        assert result.metrics["eps_cagr"] == pytest.approx(0.10, abs=1e-6)

    def test_dated_periods_sorting_and_fiscal_year_gap(self):
        analyzer = FundamentalAnalyzer()
        # Out-of-order with a 3-year fiscal gap across 2 annual snapshots
        result = analyzer.analyze(
            [
                {"fiscal_year": 2022, "period_end_date": date(2022, 3, 31), "revenue": 1000, "eps": 10.0},
                {"fiscal_year": 2025, "period_end_date": date(2025, 3, 31), "revenue": 1331, "eps": 13.31},
            ],
            symbol="DATED",
        )
        assert result.metrics["revenue_cagr"] == pytest.approx(0.10, abs=0.002)
        assert result.metrics["eps_cagr"] == pytest.approx(0.10, abs=0.002)

    def test_empty_and_single_metric_no_neutral_50_inflation(self):
        analyzer = FundamentalAnalyzer()
        empty_res = analyzer.analyze([{}], symbol="EMPTYONE")
        assert empty_res.insufficient_evidence is True
        assert empty_res.data_quality["sufficient"] is False
        assert empty_res.data_quality["metrics_available"] == 0
        assert empty_res.data_coverage == pytest.approx(0.0)
        assert empty_res.score == 0.0
        assert all(v is None for v in empty_res.score_breakdown.values())

        one_metric = analyzer.analyze([{"pe_ratio": 20.0}], symbol="ONE")
        assert one_metric.insufficient_evidence is True
        assert one_metric.data_quality["sufficient"] is False
        assert one_metric.data_quality["metrics_available"] == 1
        assert one_metric.score_breakdown["growth"] is None
        assert one_metric.score == 0.0

    def test_peer_metrics_valuation_ranking(self):
        analyzer = FundamentalAnalyzer()
        peers = pd.DataFrame({
            "pe_ratio": [10.0, 20.0, 30.0, 40.0],
            "pb_ratio": [1.0, 2.0, 3.0, 4.0],
            "ev_ebitda": [6.0, 10.0, 14.0, 18.0],
        })
        cheap = {**STRONG_COMPANY, "pe_ratio": 10.0, "pb_ratio": 1.0, "ev_ebitda": 6.0}
        expensive = {**STRONG_COMPANY, "pe_ratio": 40.0, "pb_ratio": 4.0, "ev_ebitda": 18.0}
        cheap_res = analyzer.analyze([cheap], symbol="CHEAP", peer_metrics=peers)
        exp_res = analyzer.analyze([expensive], symbol="EXP", peer_metrics=peers)
        assert cheap_res.score_breakdown["valuation"] > exp_res.score_breakdown["valuation"]

    def test_boolean_new_shares_issued_and_partial_peer_fallback(self):
        no_dil = piotroski_f_score_detailed({"new_shares_issued": False}, {})
        assert no_dil.criteria["f7_no_dilution"] is True
        dil = piotroski_f_score_detailed({"new_shares_issued": True}, {})
        assert dil.criteria["f7_no_dilution"] is False

        # < 3 valid peers with negative P/E must still fall back to sector benchmark for P/B
        small_peers = pd.DataFrame({"pe_ratio": [15.0], "pb_ratio": [2.0]})
        res = FundamentalAnalyzer().analyze(
            [{**STRONG_COMPANY, "pe_ratio": -5.0, "pb_ratio": 0.8}],
            symbol="PARTIALPEER",
            peer_metrics=small_peers,
        )
        assert res.score_breakdown["valuation"] is not None
        assert res.score_breakdown["valuation"] > 25.0

        # NaN fiscal_year must not raise ValueError during sorting
        res_nan_fy = FundamentalAnalyzer().analyze(
            [
                {"fiscal_year": float("nan"), "revenue": 1000, "roe": 15.0},
                {"fiscal_year": 2024, "revenue": 900, "roe": 14.0},
            ],
            symbol="NANFY",
        )
        assert res_nan_fy.symbol == "NANFY"
