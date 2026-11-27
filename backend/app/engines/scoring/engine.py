"""
ArthNex AI — Composite Scoring & Decision Engine

Combines fundamental, technical, ML, sentiment, and quality scores
into a unified decision with evidence and hard veto logic.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class CompositeDecision:
    """Final scored decision for a stock."""
    symbol: str
    composite_score: float = 0.0
    decision: str = "INSUFFICIENT_EVIDENCE"
    scores: dict = field(default_factory=dict)
    weights: dict = field(default_factory=dict)
    evidence: list = field(default_factory=list)
    vetoes: list = field(default_factory=list)
    data_quality: dict = field(default_factory=dict)
    timestamp: str = ""


class CompositeScorer:
    """Central decision engine combining all analysis outputs.

    Formula: S = w_F*F + w_T*T + w_M*M + w_N*N + w_Q*Q

    Default weights:
        Fundamental: 30%, Technical: 25%, ML: 20%,
        Sentiment: 10%, Quality: 15%

    Decision thresholds (calibrate with backtesting):
        80-100: Strong candidate for further evaluation
        65-79:  Potential buy / watchlist
        45-64:  Hold / watch
        25-44:  Weak candidate
        0-24:   Avoid or review for exit
    """

    DEFAULT_WEIGHTS = {
        "fundamental": 0.30,
        "technical": 0.25,
        "ml": 0.20,
        "sentiment": 0.10,
        "quality": 0.15,
    }

    DECISION_THRESHOLDS = {
        "STRONG_BUY": 80,
        "BUY": 65,
        "HOLD": 45,
        "WEAK": 25,
        "AVOID": 0,
    }

    def __init__(self, weights: Optional[dict] = None):
        self.weights = weights or self.DEFAULT_WEIGHTS.copy()

    def score(
        self,
        symbol: str,
        fundamental_score: Optional[float] = None,
        technical_score: Optional[float] = None,
        ml_score: Optional[float] = None,
        sentiment_score: Optional[float] = None,
        quality_score: Optional[float] = None,
        fundamental_evidence: Optional[list] = None,
        technical_evidence: Optional[list] = None,
        is_suspended: bool = False,
        has_stale_data: bool = False,
        liquidity_ok: bool = True,
        governance_warning: bool = False,
        data_coverage: float = 1.0,
    ) -> CompositeDecision:
        """Compute composite score and decision.

        Args:
            symbol: Stock symbol
            *_score: Individual engine scores (0-100 each)
            *_evidence: Evidence lists from individual engines
            is_suspended: Stock is suspended from trading
            has_stale_data: Market data is stale (>2 trading days old)
            liquidity_ok: Stock meets minimum liquidity threshold
            governance_warning: Corporate governance concern
            data_coverage: Fraction of expected data available (0-1)

        Returns:
            CompositeDecision with score, decision, evidence, and vetoes.
        """
        result = CompositeDecision(
            symbol=symbol,
            timestamp=datetime.now(timezone.utc).isoformat(),
            weights=self.weights.copy(),
        )

        # ── Hard vetoes (override any score) ────────────────────
        if is_suspended:
            result.vetoes.append("SUSPENDED: Stock is suspended from trading")
            result.decision = "AVOID"
            return result

        if has_stale_data:
            result.vetoes.append("STALE_DATA: Market data is not current")
            result.decision = "INSUFFICIENT_EVIDENCE"
            return result

        if not liquidity_ok:
            result.vetoes.append("ILLIQUID: Stock does not meet liquidity threshold")
            result.decision = "AVOID"
            return result

        if data_coverage < 0.3:
            result.vetoes.append("INSUFFICIENT_DATA: Less than 30% of expected metrics available")
            result.decision = "INSUFFICIENT_EVIDENCE"
            return result

        # ── Score components ────────────────────────────────────
        scores = {}
        effective_weight = 0.0

        for key, (score_val, weight_key) in {
            "fundamental": (fundamental_score, "fundamental"),
            "technical": (technical_score, "technical"),
            "ml": (ml_score, "ml"),
            "sentiment": (sentiment_score, "sentiment"),
            "quality": (quality_score, "quality"),
        }.items():
            if score_val is not None:
                scores[key] = score_val
                effective_weight += self.weights[weight_key]
            else:
                scores[key] = None

        result.scores = scores

        # ── Compute weighted composite ──────────────────────────
        if effective_weight == 0:
            result.decision = "INSUFFICIENT_EVIDENCE"
            return result

        composite = 0.0
        for key, score_val in scores.items():
            if score_val is not None:
                # Renormalize weights to account for missing scores
                normalized_weight = self.weights[key] / effective_weight
                composite += normalized_weight * score_val

        result.composite_score = round(composite, 1)

        # ── Governance warning (soft veto — downgrades but doesn't block)
        if governance_warning:
            result.composite_score = min(result.composite_score, 60)
            result.vetoes.append(
                "GOVERNANCE_WARNING: Corporate governance concern — score capped"
            )

        # ── Determine decision ──────────────────────────────────
        s = result.composite_score
        if s >= self.DECISION_THRESHOLDS["STRONG_BUY"]:
            result.decision = "STRONG_BUY"
        elif s >= self.DECISION_THRESHOLDS["BUY"]:
            result.decision = "BUY"
        elif s >= self.DECISION_THRESHOLDS["HOLD"]:
            result.decision = "HOLD"
        elif s >= self.DECISION_THRESHOLDS["WEAK"]:
            result.decision = "WATCH"
        else:
            result.decision = "AVOID"

        # ── Collect evidence ────────────────────────────────────
        all_evidence = []
        if fundamental_evidence:
            all_evidence.extend(fundamental_evidence)
        if technical_evidence:
            all_evidence.extend(technical_evidence)
        result.evidence = all_evidence

        # ── Data quality ────────────────────────────────────────
        result.data_quality = {
            "coverage": round(data_coverage, 2),
            "scores_available": len([v for v in scores.values() if v is not None]),
            "scores_total": 5,
            "effective_weight": round(effective_weight, 2),
        }

        return result
