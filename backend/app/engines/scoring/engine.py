"""
StockPile — Composite Scoring & Decision Engine

Combines fundamental, technical, ML, sentiment, and quality scores
into a unified decision with evidence, coverage requirements, and hard veto logic.
"""
from __future__ import annotations

import logging
import math
import numbers
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal

logger = logging.getLogger(__name__)


def _is_finite_real(val: object) -> bool:
    return (
        val is not None
        and not isinstance(val, bool)
        and isinstance(val, numbers.Real | Decimal)
        and math.isfinite(float(val))
    )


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
    warnings: list[str] = field(default_factory=list)
    data_coverage: float = 0.0
    insufficient_evidence: bool = False
    missing_fields: list[str] = field(default_factory=list)
    methodology_version: str = "composite-v1.0"


class CompositeScorer:
    """Central decision engine combining all analysis outputs.

    Formula: S = w_F*F + w_T*T + w_M*M + w_N*N + w_Q*Q

    Default weights:
        Fundamental: 30%, Technical: 25%, ML: 20%,
        Sentiment: 10%, Quality: 15%

    Decision thresholds:
        80-100: STRONG_BUY
        65-79:  BUY
        45-64:  HOLD
        25-44:  WATCH
        0-24:   AVOID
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

    MIN_EFFECTIVE_WEIGHT = 0.50
    MIN_SCORES_REQUIRED = 2

    def __init__(self, weights: dict | None = None):
        raw_weights = weights if weights is not None else self.DEFAULT_WEIGHTS.copy()
        expected_keys = set(self.DEFAULT_WEIGHTS.keys())
        if set(raw_weights.keys()) != expected_keys:
            raise ValueError(f"Weights keys must match {sorted(expected_keys)}")
        for k, w in raw_weights.items():
            if not _is_finite_real(w) or float(w) < 0:
                raise ValueError(f"Invalid weight for {k!r}: {w!r}")
        total_w = sum(raw_weights.values())
        if not math.isclose(total_w, 1.0, rel_tol=1e-6, abs_tol=1e-6):
            raise ValueError(f"Weights must sum to 1.0, got {total_w}")
        self.weights = {k: float(v) for k, v in raw_weights.items()}

    def score(
        self,
        symbol: str,
        fundamental_score: float | None = None,
        technical_score: float | None = None,
        ml_score: float | None = None,
        sentiment_score: float | None = None,
        quality_score: float | None = None,
        fundamental_evidence: list | None = None,
        technical_evidence: list | None = None,
        is_suspended: bool = False,
        has_stale_data: bool = False,
        liquidity_ok: bool = True,
        governance_warning: bool = False,
        data_coverage: float = 1.0,
        ml_evidence: list | None = None,
        sentiment_evidence: list | None = None,
        quality_evidence: list | None = None,
    ) -> CompositeDecision:
        """Compute composite score and decision with full veto and coverage checks."""
        result = CompositeDecision(
            symbol=symbol,
            timestamp=datetime.now(UTC).isoformat(),
            weights=self.weights.copy(),
        )

        # Validate data_coverage
        cov_invalid = (
            not _is_finite_real(data_coverage)
            or float(data_coverage) < 0.0
            or float(data_coverage) > 1.0
        )
        if cov_invalid:
            result.warnings.append(f"Invalid data_coverage={data_coverage!r}; treating as 0.0")
            effective_coverage = 0.0
        else:
            effective_coverage = float(data_coverage)
        result.data_coverage = round(effective_coverage, 4)

        # Validate component scores
        raw_inputs = {
            "fundamental": fundamental_score,
            "technical": technical_score,
            "ml": ml_score,
            "sentiment": sentiment_score,
            "quality": quality_score,
        }
        scores: dict[str, float | None] = {}
        missing_fields: list[str] = []
        effective_weight = 0.0

        for key, val in raw_inputs.items():
            if val is None:
                scores[key] = None
                missing_fields.append(key)
                continue
            if not _is_finite_real(val) or float(val) < 0.0 or float(val) > 100.0:
                result.warnings.append(
                    f"Invalid {key} score {val!r} outside [0, 100]; excluded"
                )
                scores[key] = None
                missing_fields.append(key)
                continue
            scores[key] = float(val)
            effective_weight += self.weights[key]

        result.scores = scores
        result.missing_fields = missing_fields
        scores_available = sum(1 for v in scores.values() if v is not None)

        # Always collect available evidence and data quality
        all_evidence: list = []
        for ev in (
            fundamental_evidence,
            technical_evidence,
            ml_evidence,
            sentiment_evidence,
            quality_evidence,
        ):
            if ev:
                all_evidence.extend(ev)
        result.evidence = all_evidence
        result.data_quality = {
            "coverage": round(effective_coverage, 2),
            "scores_available": scores_available,
            "scores_total": 5,
            "effective_weight": round(effective_weight, 4),
        }

        # Collect ALL applicable hard vetoes without short-circuiting
        tradability_veto = False
        epistemic_veto = False

        if is_suspended:
            result.vetoes.append("SUSPENDED: Stock is suspended from trading")
            tradability_veto = True

        if not liquidity_ok:
            result.vetoes.append("ILLIQUID: Stock does not meet liquidity threshold")
            tradability_veto = True

        if has_stale_data:
            result.vetoes.append("STALE_DATA: Market data is not current")
            epistemic_veto = True

        if effective_coverage < 0.30:
            result.vetoes.append("INSUFFICIENT_DATA: Less than 30% of expected metrics available")
            epistemic_veto = True

        if effective_weight < self.MIN_EFFECTIVE_WEIGHT or scores_available < self.MIN_SCORES_REQUIRED:
            result.vetoes.append(
                f"INSUFFICIENT_ENGINE_WEIGHT: Available engine weight {effective_weight:.2f} "
                f"({scores_available}/5 engines) below minimum threshold"
            )
            epistemic_veto = True

        if governance_warning:
            result.vetoes.append(
                "GOVERNANCE_WARNING: Corporate governance concern — score capped at 60"
            )

        if tradability_veto or epistemic_veto:
            result.insufficient_evidence = epistemic_veto
            result.decision = "AVOID" if tradability_veto else "INSUFFICIENT_EVIDENCE"
            result.composite_score = 0.0
            return result

        # Weighted renormalization across valid components
        composite = 0.0
        for key, score_val in scores.items():
            if score_val is not None:
                normalized_weight = self.weights[key] / effective_weight
                composite += normalized_weight * score_val

        result.composite_score = round(composite, 1)

        # Governance soft cap
        if governance_warning:
            result.composite_score = min(result.composite_score, 60.0)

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

        return result
