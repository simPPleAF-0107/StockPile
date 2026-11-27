"""
ArthNex AI — Stock Analysis API Router
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

from backend.app.api.schemas import AnalysisResponse, ScoreBreakdown
from backend.app.core.dependencies import get_current_user
from backend.app.data.providers.registry import get_registry
from backend.app.engines.technical.engine import TechnicalAnalyzer
from backend.app.engines.fundamental.engine import FundamentalAnalyzer
from backend.app.engines.scoring.engine import CompositeScorer
from backend.app.engines.sentiment.engine import SentimentAnalyzer
from backend.app.database.models.user import User

router = APIRouter(prefix="/analysis", tags=["Analysis"])

tech_analyzer = TechnicalAnalyzer()
fund_analyzer = FundamentalAnalyzer()
scorer = CompositeScorer()
sentiment = SentimentAnalyzer()


@router.get("/{symbol}")
async def full_analysis(
    symbol: str,
    exchange: str = "NSE",
    user: User = Depends(get_current_user),
):
    """Full stock analysis combining all engines."""
    registry = get_registry()
    provider = registry.get_primary()

    # Fetch price data
    try:
        price_df = provider.get_historical_prices(symbol, exchange)
    except Exception as e:
        raise HTTPException(502, f"Failed to fetch data: {e}")

    if price_df.empty or len(price_df) < 50:
        raise HTTPException(
            404,
            f"Insufficient data for {symbol}. Need 50+ trading days, got {len(price_df)}."
        )

    # Technical analysis
    tech_df = tech_analyzer.compute_all_indicators(price_df)
    tech_report = tech_analyzer.generate_report(tech_df)

    # Technical score (use the scorer from the technical engine module)
    tech_score = _compute_technical_score(tech_report)

    # Fundamental data (from Yahoo, limited)
    fund_metrics = {}
    fund_score = None
    try:
        from backend.app.data.providers.yahoo import YahooFinanceProvider
        yf_provider = YahooFinanceProvider()
        info = yf_provider.get_stock_info(symbol, exchange)
        fund_metrics = {
            "roe": info.get("roe"),
            "pe_ratio": info.get("pe_ratio"),
            "pb_ratio": info.get("pb_ratio"),
            "debt_to_equity": (info.get("debt_to_equity") or 0) / 100 if info.get("debt_to_equity") else None,
            "eps": info.get("eps"),
            "revenue": info.get("revenue"),
            "free_cash_flow": info.get("free_cash_flow"),
        }
        fund_report = fund_analyzer.analyze(fund_metrics)
        fund_score = fund_report.score
    except Exception:
        pass

    # Composite decision
    decision = scorer.score(
        symbol=symbol,
        fundamental_score=fund_score,
        technical_score=tech_score,
        data_coverage=0.7 if fund_score else 0.4,
    )

    latest = price_df.iloc[-1]
    return {
        "symbol": symbol,
        "exchange": exchange,
        "analysis_date": str(latest.get("date", date.today())),
        "current_price": float(latest["close"]),
        "scores": {
            "fundamental_score": round(fund_score, 1) if fund_score else None,
            "technical_score": round(tech_score, 1) if tech_score else None,
            "ml_score": None,
            "sentiment_score": None,
            "quality_score": None,
            "composite_score": decision.composite_score,
        },
        "decision": decision.decision,
        "trend": tech_report.trend,
        "momentum": tech_report.momentum,
        "volatility_regime": tech_report.volatility_regime,
        "technical_indicators": tech_report.indicators,
        "fundamental_metrics": fund_metrics,
        "evidence": decision.evidence + tech_report.evidence,
        "vetoes": decision.vetoes,
        "data_quality": decision.data_quality,
        "source": "yfinance — research data only",
    }


@router.get("/{symbol}/technical")
async def technical_analysis(
    symbol: str,
    exchange: str = "NSE",
    user: User = Depends(get_current_user),
):
    """Detailed technical analysis for a stock."""
    registry = get_registry()
    provider = registry.get_primary()

    price_df = provider.get_historical_prices(symbol, exchange)
    if price_df.empty:
        raise HTTPException(404, f"No data for {symbol}")

    tech_df = tech_analyzer.compute_all_indicators(price_df)
    report = tech_analyzer.generate_report(tech_df)

    return {
        "symbol": symbol,
        "indicators": report.indicators,
        "trend": report.trend,
        "momentum": report.momentum,
        "volatility_regime": report.volatility_regime,
        "evidence": report.evidence,
        "data_quality": report.data_quality,
    }


@router.get("/{symbol}/fundamental")
async def fundamental_analysis(
    symbol: str,
    exchange: str = "NSE",
    user: User = Depends(get_current_user),
):
    """Detailed fundamental analysis for a stock."""
    from backend.app.data.providers.yahoo import YahooFinanceProvider
    yf_provider = YahooFinanceProvider()

    try:
        info = yf_provider.get_stock_info(symbol, exchange)
    except Exception as e:
        raise HTTPException(502, f"Failed to fetch data: {e}")

    metrics = {
        "roe": info.get("roe"),
        "pe_ratio": info.get("pe_ratio"),
        "pb_ratio": info.get("pb_ratio"),
        "debt_to_equity": (info.get("debt_to_equity") or 0) / 100 if info.get("debt_to_equity") else None,
        "operating_margin": None,
        "eps": info.get("eps"),
    }

    report = fund_analyzer.analyze(metrics)

    return {
        "symbol": symbol,
        "score": report.score,
        "breakdown": {
            "growth": report.growth_score,
            "profitability": report.profitability_score,
            "valuation": report.valuation_score,
            "cash_flow": report.cash_flow_score,
            "quality": report.quality_score,
        },
        "piotroski_f_score": report.piotroski_f_score,
        "metrics": metrics,
        "evidence": report.evidence,
        "missing_metrics": report.missing_metrics,
        "data_quality": report.data_quality,
        "source": "yfinance — research data only",
    }


def _compute_technical_score(report) -> float:
    """Compute a 0-100 technical score from a TechnicalReport."""
    score = 50.0  # Neutral baseline

    # Trend alignment
    trend_map = {"BULLISH": 20, "SIDEWAYS_BULLISH": 10, "NEUTRAL": 0,
                 "SIDEWAYS_BEARISH": -10, "BEARISH": -20}
    score += trend_map.get(report.trend, 0)

    # Momentum
    mom_map = {"BULLISH": 15, "NEUTRAL": 0, "BEARISH": -15,
               "OVERBOUGHT": -5, "OVERSOLD": 5}
    score += mom_map.get(report.momentum, 0)

    # Volatility
    vol_map = {"LOW": 5, "NORMAL": 0, "HIGH": -5, "EXTREME": -15}
    score += vol_map.get(report.volatility_regime, 0)

    # Volume confirmation
    rvol = report.indicators.get("relative_volume_20d")
    if rvol and rvol > 1.5:
        score += 5
    elif rvol and rvol < 0.5:
        score -= 5

    # ADX strength
    adx = report.indicators.get("adx_14")
    if adx and adx > 25:
        score += 5

    return max(0, min(100, score))
