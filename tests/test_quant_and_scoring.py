"""
StockPile — Stage 0.3 Quantitative Factor & Composite Scoring Tests

Known-answer, missing-evidence, renormalization, and veto tests.
"""
from __future__ import annotations

import math
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from backend.app.engines.quant.factors import (
    MarketRegime,
    MeanReversionAnalyzer,
    MomentumStrategy,
    MultiFactorModel,
    compute_momentum_factor,
    compute_quality_factor,
)
from backend.app.engines.risk.engine import RiskEngine
from backend.app.engines.scoring.engine import CompositeScorer


class TestCompositeScorer:
    def test_valid_renormalization_matches_methodology(self):
        scorer = CompositeScorer()
        result = scorer.score(
            symbol="TCS",
            fundamental_score=80.0,
            technical_score=60.0,
            fundamental_evidence=[{"factor": "ROE", "value": "25%"}],
            technical_evidence=[{"factor": "Trend", "value": "BULLISH"}],
        )
        # (0.30 * 80 + 0.25 * 60) / (0.30 + 0.25) = 39 / 0.55 = 70.909...
        assert result.composite_score == pytest.approx(70.9, abs=1e-6)
        assert result.decision == "BUY"
        assert result.insufficient_evidence is False
        assert result.data_quality["effective_weight"] == pytest.approx(0.55, abs=1e-6)
        assert len(result.evidence) == 2

    def test_low_weight_single_component_blocked_as_insufficient_evidence(self):
        scorer = CompositeScorer()
        result = scorer.score(symbol="SENTONLY", sentiment_score=95.0)
        assert result.decision == "INSUFFICIENT_EVIDENCE"
        assert result.insufficient_evidence is True
        assert result.composite_score == 0.0
        assert any("INSUFFICIENT_ENGINE_WEIGHT" in v for v in result.vetoes)

    def test_single_component_even_with_higher_weight_blocked(self):
        scorer = CompositeScorer()
        result = scorer.score(symbol="FUNDONLY", fundamental_score=90.0)
        assert result.decision == "INSUFFICIENT_EVIDENCE"
        assert result.insufficient_evidence is True

    def test_nan_and_out_of_range_scores_sanitized_not_avoid(self):
        scorer = CompositeScorer()
        result = scorer.score(
            symbol="BADSCORE",
            fundamental_score=float("nan"),
            technical_score=150.0,
            ml_score=70.0,
            quality_score=70.0,
        )
        # NaN and 150.0 are invalid -> excluded with warnings, remaining ml(0.20)+quality(0.15)=0.35 < 0.50
        assert result.decision == "INSUFFICIENT_EVIDENCE"
        assert result.insufficient_evidence is True
        assert not math.isnan(result.composite_score)
        assert len(result.warnings) >= 2
        assert "fundamental" in result.missing_fields
        assert "technical" in result.missing_fields

    def test_governance_warning_caps_score_at_60(self):
        scorer = CompositeScorer()
        result = scorer.score(
            symbol="GOV",
            fundamental_score=90.0,
            technical_score=90.0,
            ml_score=90.0,
            governance_warning=True,
        )
        assert result.composite_score == 60.0
        assert result.decision == "HOLD"
        assert any("GOVERNANCE_WARNING" in v for v in result.vetoes)

    def test_threshold_boundaries(self):
        scorer = CompositeScorer()
        cases = [
            (80.0, "STRONG_BUY"),
            (79.9, "BUY"),
            (65.0, "BUY"),
            (64.9, "HOLD"),
            (45.0, "HOLD"),
            (44.9, "WATCH"),
            (25.0, "WATCH"),
            (24.9, "AVOID"),
        ]
        for val, expected in cases:
            res = scorer.score(
                symbol="BND",
                fundamental_score=val,
                technical_score=val,
                ml_score=val,
            )
            assert res.decision == expected, f"Expected {expected} for {val}, got {res.decision}"

    def test_multiple_vetoes_all_collected_without_short_circuiting(self):
        scorer = CompositeScorer()
        result = scorer.score(
            symbol="MULTIVETO",
            fundamental_score=80.0,
            technical_score=75.0,
            fundamental_evidence=[{"factor": "ROE", "value": "20%"}],
            is_suspended=True,
            has_stale_data=True,
            liquidity_ok=False,
            data_coverage=0.1,
        )
        assert result.decision == "AVOID"
        assert any("SUSPENDED" in v for v in result.vetoes)
        assert any("STALE_DATA" in v for v in result.vetoes)
        assert any("ILLIQUID" in v for v in result.vetoes)
        assert any("INSUFFICIENT_DATA" in v for v in result.vetoes)
        assert result.scores["fundamental"] == 80.0
        assert result.data_quality["coverage"] == 0.1
        assert len(result.evidence) == 1


class TestMultiFactorAndQuant:
    def test_one_row_cross_section_returns_nan(self):
        df = pd.DataFrame([
            {
                "pb_ratio": 2.0,
                "pe_ratio": 15.0,
                "return_252d": 0.25,
                "return_20d": 0.05,
                "roe": 20.0,
                "volatility_60d": 0.20,
                "market_cap": 10_000,
            }
        ])
        res = MultiFactorModel().score(df)
        assert res.value.isna().all()
        assert res.momentum.isna().all()
        assert res.quality.isna().all()
        assert res.low_volatility.isna().all()
        assert res.size.isna().all()
        assert res.composite.isna().all()
        assert res.insufficient_evidence is True

    def test_missing_factors_renormalized_or_nan_never_05(self):
        # 3 stocks: row 0 has value+quality+size (weight=0.60 >= 0.50),
        # row 1 has size only (weight=0.10 < 0.50 -> NaN), row 2 has all factors
        df = pd.DataFrame([
            {"pb_ratio": 1.0, "roe": 15.0, "market_cap": 100.0},
            {"market_cap": 200.0},
            {"pb_ratio": 2.0, "roe": 25.0, "market_cap": 300.0},
        ])
        res = MultiFactorModel().score(df)
        # Value ranks: row 0 pb=1.0 -> 1.0, row 2 pb=2.0 -> 0.5
        # Quality ranks: row 0 roe=15 -> 0.5, row 2 roe=25 -> 1.0
        # Size ranks: row 0 mcap=100 -> 1.0, row 1 mcap=200 -> 2/3, row 2 mcap=300 -> 1/3
        expected_row0 = (0.25 * 1.0 + 0.25 * 0.5 + 0.10 * 1.0) / 0.60
        assert res.composite.iloc[0] == pytest.approx(expected_row0, abs=1e-6)
        assert pd.isna(res.composite.iloc[1])

    def test_compounded_12_1_momentum_beats_additive_bug(self):
        df = pd.DataFrame([
            {"return_252d": 1.00, "return_20d": 0.50},  # (2.0/1.5)-1 = 0.3333
            {"return_252d": 0.40, "return_20d": 0.00},  # (1.4/1.0)-1 = 0.4000
        ])
        mom = compute_momentum_factor(df)
        assert mom.iloc[1] > mom.iloc[0]
        assert mom.iloc[0] == pytest.approx(0.5, abs=1e-6)
        assert mom.iloc[1] == pytest.approx(1.0, abs=1e-6)

    def test_quality_factor_ranks_piotroski_consistently(self):
        df = pd.DataFrame([
            {"piotroski_f_score": 3},
            {"piotroski_f_score": 6},
            {"piotroski_f_score": 9},
        ])
        q = compute_quality_factor(df)
        assert q.iloc[0] == pytest.approx(1 / 3, abs=1e-6)
        assert q.iloc[2] == pytest.approx(1.0, abs=1e-6)

    def test_cross_sectional_momentum_input_types_and_skip_zero(self):
        # Wealth index over 10 bars: A triples, B doubles, C halves
        dates = pd.date_range("2024-01-01", periods=10, freq="B")
        wealth = pd.DataFrame({
            "A": np.linspace(1.0, 3.0, 10),
            "B": np.linspace(1.0, 2.0, 10),
            "C": np.linspace(1.0, 0.5, 10),
        }, index=dates)
        ranks = MomentumStrategy.cross_sectional_momentum(
            wealth, lookback=10, skip_recent=0, top_pct=1.0, input_type="wealth_index"
        )
        assert ranks["A"] == pytest.approx(1.0, abs=1e-6)
        assert ranks["C"] == pytest.approx(1 / 3, abs=1e-6)

        # Daily returns equivalent check
        daily_ret = wealth.pct_change().fillna(0.0)
        ranks_ret = MomentumStrategy.cross_sectional_momentum(
            daily_ret, lookback=10, skip_recent=2, top_pct=1.0, input_type="daily_returns"
        )
        assert ranks_ret["A"] > ranks_ret["B"] > ranks_ret["C"]

        # Short series returns empty Series instead of IndexError
        assert MomentumStrategy.cross_sectional_momentum(
            wealth.iloc[:5], lookback=10, skip_recent=2
        ).empty
        with pytest.raises(ValueError):
            MomentumStrategy.cross_sectional_momentum(wealth, lookback=10, skip_recent=21)

    def test_time_series_momentum_nan_and_non_positive(self):
        s_nan = pd.Series([100.0] * 19 + [np.nan])
        assert MomentumStrategy.time_series_momentum(s_nan, lookback=20) == "INSUFFICIENT_DATA"
        s_zero = pd.Series([0.0] + [100.0] * 19)
        assert MomentumStrategy.time_series_momentum(s_zero, lookback=20) == "INSUFFICIENT_DATA"

    def test_market_regime_nan_tails_and_stale_vix(self):
        dates = pd.date_range("2024-01-01", periods=220, freq="B")
        idx = pd.DataFrame({"date": dates, "close": np.linspace(20000, 23000, 220)})
        stale_vix = pd.DataFrame({
            "date": [dates[0]],
            "close": [45.0],
        })
        res = MarketRegime().detect(idx, vix_df=stale_vix)
        assert res["regime"] == "BULL"

        idx_nan = idx.copy()
        idx_nan.iloc[-1, idx_nan.columns.get_loc("close")] = np.nan
        assert MarketRegime().detect(idx_nan)["regime"] == "UNKNOWN"

    def test_half_life_geometric_decay_and_oscillatory_rejection(self):
        t = np.arange(65, dtype=float)
        # y_t = 10 * 0.9^t => delta y_t = -0.1 * y_{t-1} => exact half_life = -ln(2)/ln(0.9)
        close = pd.Series(np.exp(10.0 * (0.9 ** t)))
        hl = MeanReversionAnalyzer.half_life(close)
        assert hl == pytest.approx(-np.log(2) / np.log(0.9), abs=1e-4)

        # Oscillatory beta <= -1 must return None
        osc = pd.Series(np.exp((-0.5) ** t))
        assert MeanReversionAnalyzer.half_life(osc) is None

    def test_numpy_and_decimal_numeric_scalars_accepted(self):
        scored = CompositeScorer().score(
            "SCALAR",
            fundamental_score=np.float32(80.0),
            technical_score=np.int64(70),
            ml_score=Decimal("60.0"),
        )
        assert scored.insufficient_evidence is False
        assert scored.scores["technical"] == 70.0
        assert scored.scores["ml"] == 60.0

        risk_ok = RiskEngine().validate_trade(
            portfolio_value=Decimal("5000.0"),
            cash_balance=Decimal("5000.0"),
            entry_price=np.float32(100.0),
            stop_loss=np.float32(97.5),
            quantity=np.int64(10),
            avg_daily_volume=np.int64(50_000),
        )
        assert risk_ok.passed is True

