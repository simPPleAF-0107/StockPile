"""
StockPile — Canonical Engine Contract & Deterministic Adapters (ADR-008)

Defines the unified `AnalysisResult` Pydantic v2 contract consumed across
analytical engines, FastAPI endpoints, PostgreSQL `stock_analyses`, and UI.
"""
from __future__ import annotations

import math
import numbers
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from backend.app.engines.fundamental.engine import FundamentalResult
from backend.app.engines.quant.factors import FactorScores
from backend.app.engines.risk.engine import PortfolioRiskReport, RiskCheckResult
from backend.app.engines.scoring.engine import CompositeDecision
from backend.app.engines.sentiment.engine import AggregateSentiment
from backend.app.engines.technical.engine import TechnicalResult


def _to_finite_float(val: Any) -> float | None:
    """Convert numeric scalar to finite Python float, or return None."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, numbers.Real | Decimal):
        num = float(val)
        return num if math.isfinite(num) else None
    return None


def _sanitize_json_value(val: Any, warnings: list[str] | None = None, path: str = "") -> Any:
    """Convert NumPy/Decimal/date scalars cleanly and strip non-finite floats."""
    if val is None or isinstance(val, bool | str | int):
        if isinstance(val, bool):
            return val
        if isinstance(val, int):
            return int(val)
        return val
    if isinstance(val, numbers.Real | Decimal):
        num = float(val)
        if not math.isfinite(num):
            if warnings is not None and path:
                warnings.append(f"Non-finite value stripped at {path}")
            return None
        return num
    if isinstance(val, datetime | date):
        return val.isoformat()
    if isinstance(val, dict):
        return {
            str(k): _sanitize_json_value(v, warnings=warnings, path=f"{path}.{k}" if path else str(k))
            for k, v in val.items()
        }
    if isinstance(val, list | tuple):
        return [
            _sanitize_json_value(item, warnings=warnings, path=f"{path}[{idx}]")
            for idx, item in enumerate(val)
        ]
    return str(val)


def _assert_no_non_finite(val: Any, path: str = "payload") -> None:
    """Reject NaN/Inf anywhere inside direct `AnalysisResult` construction."""
    if isinstance(val, bool):
        return
    if isinstance(val, numbers.Real | Decimal):
        if not math.isfinite(float(val)):
            raise ValueError(f"Non-finite numeric value at {path}: {val!r}")
        return
    if isinstance(val, dict):
        for k, v in val.items():
            _assert_no_non_finite(v, f"{path}.{k}")
    elif isinstance(val, list | tuple):
        for idx, item in enumerate(val):
            _assert_no_non_finite(item, f"{path}[{idx}]")


class AnalysisResult(BaseModel):
    """Canonical ADR-008 output contract shared across all analytical components."""

    symbol: str = Field(min_length=1, max_length=32)
    component: str = Field(min_length=1, max_length=32)
    score: float | None = None
    signals: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    data_timestamp: str | None = None
    data_coverage: float = 0.0
    confidence: float | None = None
    methodology_version: str = Field(min_length=1, max_length=64)
    insufficient_evidence: bool = False
    missing_fields: list[str] = Field(default_factory=list)
    decision: str | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)

    @field_validator("symbol", "component", "methodology_version", mode="before")
    @classmethod
    def _strip_non_empty(cls, v: Any) -> str:
        if not isinstance(v, str) or not v.strip():
            raise ValueError("Must be a non-empty string")
        return v.strip()

    @field_validator("data_timestamp", mode="before")
    @classmethod
    def _validate_data_timestamp(cls, v: Any) -> str | None:
        if v is None:
            return None
        if isinstance(v, datetime):
            dt = v if v.tzinfo is not None else v.replace(tzinfo=UTC)
            return dt.astimezone(UTC).isoformat()
        if isinstance(v, date):
            return v.isoformat()
        if not isinstance(v, str) or not v.strip():
            raise ValueError("data_timestamp must be a non-empty ISO-8601 string or None")
        s = v.strip()
        try:
            if len(s) == 10 and s[4] == "-" and s[7] == "-":
                date.fromisoformat(s)
                return s
            datetime.fromisoformat(s.replace("Z", "+00:00"))
            return s
        except ValueError as exc:
            raise ValueError(f"data_timestamp must be valid ISO-8601 date/datetime, got {v!r}") from exc

    @field_validator("score", mode="before")
    @classmethod
    def _validate_score(cls, v: Any) -> float | None:
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, numbers.Real | Decimal):
            raise ValueError(f"Score must be numeric or None, got {v!r}")
        num = float(v)
        if not math.isfinite(num) or num < 0.0 or num > 100.0:
            raise ValueError(f"Score must be finite within [0, 100], got {v!r}")
        return round(num, 4)

    @field_validator("data_coverage", mode="before")
    @classmethod
    def _validate_coverage(cls, v: Any) -> float:
        if isinstance(v, bool) or not isinstance(v, numbers.Real | Decimal):
            raise ValueError(f"data_coverage must be numeric, got {v!r}")
        num = float(v)
        if not math.isfinite(num) or num < 0.0 or num > 1.0:
            raise ValueError(f"data_coverage must be finite within [0, 1], got {v!r}")
        return round(num, 4)

    @field_validator("confidence", mode="before")
    @classmethod
    def _validate_confidence(cls, v: Any) -> float | None:
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, numbers.Real | Decimal):
            raise ValueError(f"confidence must be numeric or None, got {v!r}")
        num = float(v)
        if not math.isfinite(num) or num < 0.0 or num > 1.0:
            raise ValueError(f"confidence must be finite within [0, 1], got {v!r}")
        return round(num, 4)

    @field_validator("signals", "evidence", "provenance", "metrics")
    @classmethod
    def _validate_finite_structures(cls, v: Any) -> Any:
        _assert_no_non_finite(v)
        return v

    @model_validator(mode="after")
    def _enforce_insufficient_evidence_invariant(self) -> AnalysisResult:
        if self.insufficient_evidence and self.score is not None:
            raise ValueError("score must be None when insufficient_evidence=True")
        if not self.insufficient_evidence and self.score is None:
            raise ValueError("score is required when insufficient_evidence=False")
        return self


def unavailable_analysis_result(
    symbol: str,
    component: str,
    reason: str,
    *,
    methodology_version: str = "1.0",
    data_timestamp: str | None = None,
    missing_fields: list[str] | None = None,
    provenance: dict[str, Any] | None = None,
) -> AnalysisResult:
    """Construct an explicit insufficient-evidence result without fabricating scores."""
    return AnalysisResult(
        symbol=symbol,
        component=component,
        score=None,
        signals=[],
        evidence=[],
        warnings=[reason],
        data_timestamp=data_timestamp,
        data_coverage=0.0,
        methodology_version=methodology_version,
        insufficient_evidence=True,
        missing_fields=list(missing_fields or []),
        decision="INSUFFICIENT_EVIDENCE" if component == "composite" else None,
        provenance=_sanitize_json_value(provenance or {}),
        metrics={},
    )


def adapt_technical_result(
    result: TechnicalResult,
    *,
    data_timestamp: str | None = None,
    provenance: dict[str, Any] | None = None,
) -> AnalysisResult:
    """Adapt Stage 0.3 `TechnicalResult` onto canonical `AnalysisResult`."""
    warnings = list(result.warnings)
    insufficient = bool(
        result.insufficient_evidence or not result.data_quality.get("sufficient", False)
    )
    score = None if insufficient else _to_finite_float(result.score)
    if not insufficient and score is None:
        insufficient = True
        warnings.append("Technical score was non-finite; treated as insufficient evidence")

    signals = [
        {"name": str(k), "value": _sanitize_json_value(v, warnings, f"signals.{k}")}
        for k, v in result.signals.items()
    ]
    if result.score_breakdown:
        signals.append({
            "name": "score_breakdown",
            "value": _sanitize_json_value(result.score_breakdown, warnings, "score_breakdown"),
        })

    return AnalysisResult(
        symbol=result.symbol or "UNKNOWN",
        component="technical",
        score=score,
        signals=signals,
        evidence=_sanitize_json_value(result.evidence, warnings, "evidence"),
        warnings=warnings,
        data_timestamp=data_timestamp or result.data_timestamp,
        data_coverage=_to_finite_float(result.data_coverage) or 0.0,
        methodology_version=result.methodology_version,
        insufficient_evidence=insufficient,
        missing_fields=list(result.missing_fields),
        provenance=_sanitize_json_value(
            {
                "data_quality": result.data_quality,
                "score_breakdown": result.score_breakdown,
                **(provenance or {}),
            },
            warnings,
            "provenance",
        ),
        metrics=_sanitize_json_value(result.indicators, warnings, "indicators"),
    )


def adapt_fundamental_result(
    result: FundamentalResult,
    *,
    data_timestamp: str | None = None,
    provenance: dict[str, Any] | None = None,
) -> AnalysisResult:
    """Adapt Stage 0.3 `FundamentalResult` onto canonical `AnalysisResult`."""
    warnings = list(result.warnings)
    insufficient = bool(
        result.insufficient_evidence or not result.data_quality.get("sufficient", False)
    )
    score = None if insufficient else _to_finite_float(result.score)
    if not insufficient and score is None:
        insufficient = True
        warnings.append("Fundamental score was non-finite; treated as insufficient evidence")

    signals: list[dict[str, Any]] = []
    for dim, val in result.score_breakdown.items():
        signals.append({
            "name": f"dimension_{dim}",
            "value": _sanitize_json_value(val, warnings, f"score_breakdown.{dim}"),
        })

    if result.piotroski_detail is not None:
        signals.append({
            "name": "piotroski_f_score",
            "value": result.piotroski_detail.raw_score,
            "evaluable_criteria": result.piotroski_detail.evaluable_criteria,
            "normalized_score_0_100": result.piotroski_detail.normalized_score_0_100,
            "insufficient_evidence": result.piotroski_detail.insufficient_evidence,
            "proxies_used": dict(result.piotroski_detail.proxies_used),
        })
    if result.altman_z is not None:
        z_val = _to_finite_float(result.altman_z)
        if z_val is not None:
            signals.append({"name": "altman_z_score", "value": round(z_val, 4)})

    missing = list(result.missing_fields or result.missing_metrics)
    return AnalysisResult(
        symbol=result.symbol or "UNKNOWN",
        component="fundamental",
        score=score,
        signals=signals,
        evidence=_sanitize_json_value(result.evidence, warnings, "evidence"),
        warnings=warnings,
        data_timestamp=data_timestamp or result.data_timestamp,
        data_coverage=_to_finite_float(result.data_coverage) or 0.0,
        methodology_version=result.methodology_version,
        insufficient_evidence=insufficient,
        missing_fields=missing,
        provenance=_sanitize_json_value(
            {
                "data_quality": result.data_quality,
                "score_breakdown": result.score_breakdown,
                "piotroski_score": result.piotroski_score,
                "altman_z": result.altman_z,
                **(provenance or {}),
            },
            warnings,
            "provenance",
        ),
        metrics=_sanitize_json_value(result.metrics, warnings, "metrics"),
    )


def adapt_sentiment_result(
    result: AggregateSentiment | None,
    *,
    symbol: str = "",
    items_count: int = 0,
    data_timestamp: str | None = None,
    provenance: dict[str, Any] | None = None,
) -> AnalysisResult:
    """Adapt `AggregateSentiment` cleanly; never emit placeholder 50.0 when no news exists."""
    sym = (result.symbol if result and result.symbol else symbol) or "UNKNOWN"
    analyzed = (
        (int(result.num_positive) + int(result.num_negative) + int(result.num_neutral))
        if result is not None
        else 0
    )
    if result is None or items_count <= 0 or analyzed <= 0:
        return unavailable_analysis_result(
            symbol=sym,
            component="sentiment",
            reason="No news or corporate-event texts available for sentiment scoring",
            methodology_version="sentiment-v1.0",
            data_timestamp=data_timestamp,
            missing_fields=["news_events"],
            provenance={"items_analyzed": 0, **(provenance or {})},
        )

    warnings: list[str] = []
    score = _to_finite_float(result.score)
    insufficient = score is None
    if insufficient:
        warnings.append("Sentiment score was non-finite")

    signals = [
        {"name": "positive_count", "value": int(result.num_positive)},
        {"name": "negative_count", "value": int(result.num_negative)},
        {"name": "neutral_count", "value": int(result.num_neutral)},
        {"name": "high_impact_events", "value": len(result.high_impact_events)},
    ]
    return AnalysisResult(
        symbol=sym,
        component="sentiment",
        score=score,
        signals=signals,
        evidence=_sanitize_json_value(result.evidence, warnings, "evidence"),
        warnings=warnings,
        data_timestamp=data_timestamp,
        data_coverage=1.0,
        methodology_version="sentiment-v1.0",
        insufficient_evidence=insufficient,
        missing_fields=[],
        provenance=_sanitize_json_value(
            {
                "items_analyzed": items_count,
                "high_impact_events": result.high_impact_events,
                **(provenance or {}),
            },
            warnings,
            "provenance",
        ),
        metrics={
            "num_positive": int(result.num_positive),
            "num_negative": int(result.num_negative),
            "num_neutral": int(result.num_neutral),
        },
    )


def adapt_quant_result(
    symbol: str,
    factor_scores: FactorScores | None,
    *,
    row_index: Any = 0,
    regime: dict[str, Any] | None = None,
    data_timestamp: str | None = None,
    provenance: dict[str, Any] | None = None,
) -> AnalysisResult:
    """Adapt Stage 0.3 `FactorScores` (0-1 -> 0-100) + `MarketRegime` onto `AnalysisResult`."""
    warnings: list[str] = []
    signals: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {}

    if regime is not None:
        reg_clean = _sanitize_json_value(regime, warnings, "regime")
        signals.append({"name": "market_regime", "value": reg_clean.get("regime", "UNKNOWN")})
        if reg_clean.get("regime") and reg_clean.get("regime") != "UNKNOWN":
            evidence.append({
                "factor": "Market Regime",
                "value": reg_clean["regime"],
                "detail": f"Confidence {reg_clean.get('confidence', 0)} from benchmark trend/vol",
                "sentiment": (
                    "positive"
                    if reg_clean["regime"] == "BULL"
                    else "negative"
                    if reg_clean["regime"] in ("BEAR", "CRISIS")
                    else "neutral"
                ),
            })

    if factor_scores is None:
        return AnalysisResult(
            symbol=symbol,
            component="quant",
            score=None,
            signals=signals,
            evidence=evidence,
            warnings=warnings + ["Cross-sectional factor universe unavailable (< 2 instruments)"],
            data_timestamp=data_timestamp,
            data_coverage=0.0,
            methodology_version="quant-v1.0",
            insufficient_evidence=True,
            missing_fields=["value", "momentum", "quality", "low_volatility", "size"],
            provenance=_sanitize_json_value({"regime": regime, **(provenance or {})}),
            metrics=metrics,
        )

    warnings.extend(factor_scores.warnings)
    row_factors: dict[str, float | None] = {}
    missing_fields: list[str] = []
    for name in ("value", "momentum", "quality", "low_volatility", "size"):
        ser = getattr(factor_scores, name)
        raw_val = ser.loc[row_index] if row_index in ser.index else None
        clean_val = _to_finite_float(raw_val)
        row_factors[name] = round(clean_val * 100.0, 2) if clean_val is not None else None
        if clean_val is None:
            missing_fields.append(name)
        signals.append({"name": f"factor_{name}", "value": row_factors[name]})

    raw_comp = (
        factor_scores.composite.loc[row_index]
        if row_index in factor_scores.composite.index
        else None
    )
    comp_float = _to_finite_float(raw_comp)
    insufficient = comp_float is None
    score = round(comp_float * 100.0, 1) if comp_float is not None else None

    active_weight = sum(
        factor_scores.weights.get(k, 0.0)
        for k, v in row_factors.items()
        if v is not None
    )
    if score is not None:
        evidence.append({
            "factor": "Multi-Factor Quant Rank",
            "value": f"{score:.1f}/100",
            "detail": f"Cross-sectional composite across {5 - len(missing_fields)}/5 factors",
            "sentiment": "positive" if score >= 65 else "negative" if score < 40 else "neutral",
        })

    metrics.update(row_factors)
    return AnalysisResult(
        symbol=symbol,
        component="quant",
        score=score,
        signals=signals,
        evidence=evidence,
        warnings=warnings,
        data_timestamp=data_timestamp,
        data_coverage=round(min(1.0, max(0.0, active_weight)), 4),
        methodology_version="quant-v1.0",
        insufficient_evidence=insufficient,
        missing_fields=missing_fields,
        provenance=_sanitize_json_value(
            {
                "data_quality": factor_scores.data_quality,
                "weights": factor_scores.weights,
                "regime": regime,
                **(provenance or {}),
            },
            warnings,
            "provenance",
        ),
        metrics=metrics,
    )


def adapt_risk_result(
    symbol: str,
    *,
    check_result: RiskCheckResult | None = None,
    portfolio_report: PortfolioRiskReport | None = None,
    data_timestamp: str | None = None,
    provenance: dict[str, Any] | None = None,
) -> AnalysisResult:
    """Adapt Stage 0.3 `RiskEngine` check or portfolio report onto `AnalysisResult`."""
    if check_result is None and portfolio_report is None:
        return unavailable_analysis_result(
            symbol=symbol,
            component="risk",
            reason="No risk check or portfolio report provided",
            methodology_version="risk-v1.0",
            data_timestamp=data_timestamp,
            provenance=provenance,
        )

    warnings: list[str] = []
    signals: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    missing_fields: list[str] = []
    metrics: dict[str, Any] = {}
    cov_parts: list[float] = []
    insufficient = False
    score: float | None = None
    decision: str | None = None

    if check_result is not None:
        warnings.extend(check_result.warnings)
        warnings.extend(check_result.rejections)
        missing_fields.extend(check_result.missing_fields)
        insufficient = bool(check_result.insufficient_evidence)
        cov_parts.append(_to_finite_float(check_result.data_coverage) or 0.0)
        decision = (
            "INSUFFICIENT_EVIDENCE"
            if insufficient
            else "RISK_PASSED"
            if check_result.passed
            else "RISK_REJECTED"
        )
        score = None if insufficient else (100.0 if check_result.passed else 0.0)
        for chk in check_result.checks:
            signals.append(_sanitize_json_value(chk, warnings, "risk.checks"))
        if check_result.rejections:
            evidence.append({
                "factor": "Risk Gates",
                "value": "REJECTED",
                "detail": "; ".join(check_result.rejections),
                "sentiment": "negative",
            })
        else:
            evidence.append({
                "factor": "Risk Gates",
                "value": "PASSED",
                "detail": "All evaluated pre-trade risk gates satisfied",
                "sentiment": "positive",
            })

    if portfolio_report is not None:
        warnings.extend(portfolio_report.warnings)
        warnings.extend(w for w in portfolio_report.risk_warnings if w not in warnings)
        missing_fields.extend(portfolio_report.missing_fields)
        cov_parts.append(_to_finite_float(portfolio_report.data_coverage) or 0.0)
        if portfolio_report.insufficient_evidence:
            insufficient = True
            score = None
            decision = "INSUFFICIENT_EVIDENCE"
        metrics.update(
            _sanitize_json_value(
                {
                    "portfolio_value": portfolio_report.portfolio_value,
                    "portfolio_volatility": portfolio_report.portfolio_volatility,
                    "var_95": portfolio_report.var_95,
                    "max_drawdown": portfolio_report.max_drawdown,
                },
                warnings,
                "portfolio_report",
            )
        )

    if check_result is None:
        insufficient = True
        score = None
        decision = "INSUFFICIENT_EVIDENCE"
        if portfolio_report is None or not portfolio_report.insufficient_evidence:
            warnings.append(
                "Pre-trade RiskCheckResult unavailable; portfolio metrics reported without trade-gate score"
            )

    coverage = min(cov_parts) if cov_parts else 0.0

    return AnalysisResult(
        symbol=symbol,
        component="risk",
        score=score,
        signals=signals,
        evidence=evidence,
        warnings=list(dict.fromkeys(warnings)),
        data_timestamp=data_timestamp,
        data_coverage=round(min(1.0, max(0.0, coverage)), 4),
        methodology_version="risk-v1.0",
        insufficient_evidence=insufficient,
        missing_fields=list(dict.fromkeys(missing_fields)),
        decision=decision,
        provenance=_sanitize_json_value(provenance or {}, warnings, "provenance"),
        metrics=metrics,
    )


def adapt_composite_result(
    decision: CompositeDecision,
    *,
    data_timestamp: str | None = None,
    provenance: dict[str, Any] | None = None,
) -> AnalysisResult:
    """Adapt Stage 0.3 `CompositeDecision` onto canonical `AnalysisResult`."""
    warnings = list(decision.warnings) + list(decision.vetoes)
    raw_score = _to_finite_float(decision.composite_score)
    insufficient = bool(
        decision.insufficient_evidence
        or decision.decision == "INSUFFICIENT_EVIDENCE"
        or raw_score is None
    )
    final_decision = decision.decision
    if insufficient:
        score = None
        if final_decision != "INSUFFICIENT_EVIDENCE":
            warnings.append(
                f"Composite score insufficient or non-finite; overrode decision {final_decision!r} to INSUFFICIENT_EVIDENCE"
            )
            final_decision = "INSUFFICIENT_EVIDENCE"
    else:
        score = raw_score

    signals = [
        {"name": f"score_{k}", "value": _sanitize_json_value(v, warnings, f"scores.{k}")}
        for k, v in decision.scores.items()
    ]
    if decision.vetoes:
        signals.append({"name": "vetoes", "value": list(decision.vetoes)})

    return AnalysisResult(
        symbol=decision.symbol or "UNKNOWN",
        component="composite",
        score=score,
        signals=signals,
        evidence=_sanitize_json_value(decision.evidence, warnings, "evidence"),
        warnings=list(dict.fromkeys(warnings)),
        data_timestamp=data_timestamp or decision.timestamp or None,
        data_coverage=_to_finite_float(decision.data_coverage) or 0.0,
        methodology_version=decision.methodology_version,
        insufficient_evidence=insufficient,
        missing_fields=list(decision.missing_fields),
        decision=final_decision,
        provenance=_sanitize_json_value(
            {
                "data_quality": decision.data_quality,
                "weights": decision.weights,
                "vetoes": decision.vetoes,
                **(provenance or {}),
            },
            warnings,
            "provenance",
        ),
        metrics=_sanitize_json_value(decision.scores, warnings, "scores"),
    )
