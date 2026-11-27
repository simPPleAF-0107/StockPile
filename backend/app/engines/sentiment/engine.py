"""
ArthNex AI — Sentiment Analysis Engine

Rule-based + NLP sentiment classification for financial text.
Processes corporate announcements, news headlines, and earnings reports.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════
# Keyword-based Rules (fast, no ML required)
# ═══════════════════════════════════════════════════════════════════

POSITIVE_KEYWORDS = {
    "revenue growth", "profit growth", "beats estimates", "strong results",
    "record revenue", "dividend declared", "buyback", "share buyback",
    "upgrade", "outperform", "expansion", "new orders", "deal win",
    "market share gain", "margin expansion", "debt reduction",
    "promoter buying", "bulk deal buy", "FII buying", "DII buying",
    "approval received", "patent granted", "partnership", "acquisition",
    "capacity expansion", "positive outlook", "guidance raised",
    "stock split", "bonus shares", "rights issue",
}

NEGATIVE_KEYWORDS = {
    "revenue decline", "profit decline", "loss", "net loss",
    "misses estimates", "downgrade", "underperform",
    "debt increase", "promoter selling", "promoter pledge",
    "SEBI penalty", "regulatory action", "fraud", "audit qualification",
    "credit downgrade", "default", "bankruptcy", "insolvency",
    "management resignation", "CFO exit", "CEO resignation",
    "FII selling", "bulk deal sell", "margin contraction",
    "guidance cut", "capex cut", "plant shutdown",
    "NCLT", "winding up", "delisting",
}

HIGH_IMPACT_EVENTS = {
    "quarterly results", "annual results", "dividend",
    "stock split", "bonus", "buyback", "rights issue",
    "merger", "acquisition", "demerger",
    "regulatory order", "SEBI order", "penalty",
    "credit rating change", "board meeting outcome",
    "management change", "CEO appointment",
}


@dataclass
class SentimentResult:
    """Sentiment analysis result for a text/event."""
    text: str
    sentiment: str = "NEUTRAL"  # POSITIVE, NEGATIVE, NEUTRAL
    confidence: float = 0.5
    impact: str = "LOW"  # HIGH, MEDIUM, LOW
    keywords_matched: list = field(default_factory=list)
    companies_mentioned: list = field(default_factory=list)


@dataclass
class AggregateSentiment:
    """Aggregated sentiment for a stock from multiple sources."""
    symbol: str
    score: float = 50.0  # 0 (most negative) to 100 (most positive)
    num_positive: int = 0
    num_negative: int = 0
    num_neutral: int = 0
    high_impact_events: list = field(default_factory=list)
    evidence: list = field(default_factory=list)


class SentimentAnalyzer:
    """Financial sentiment analysis engine.

    Uses rule-based classification first (fast, no GPU needed),
    with optional FinBERT integration for more nuanced analysis.
    """

    def __init__(self, use_finbert: bool = False):
        self.use_finbert = use_finbert
        self._finbert_model = None
        self._finbert_tokenizer = None

    def analyze_text(self, text: str) -> SentimentResult:
        """Classify sentiment of a single text (headline, announcement, etc.)."""
        result = SentimentResult(text=text)
        text_lower = text.lower()

        # Rule-based classification
        pos_matches = [kw for kw in POSITIVE_KEYWORDS if kw in text_lower]
        neg_matches = [kw for kw in NEGATIVE_KEYWORDS if kw in text_lower]
        impact_matches = [kw for kw in HIGH_IMPACT_EVENTS if kw in text_lower]

        result.keywords_matched = pos_matches + neg_matches

        # Determine sentiment
        pos_count = len(pos_matches)
        neg_count = len(neg_matches)

        if pos_count > neg_count:
            result.sentiment = "POSITIVE"
            result.confidence = min(0.9, 0.5 + 0.1 * pos_count)
        elif neg_count > pos_count:
            result.sentiment = "NEGATIVE"
            result.confidence = min(0.9, 0.5 + 0.1 * neg_count)
        else:
            result.sentiment = "NEUTRAL"
            result.confidence = 0.5

        # Impact assessment
        if impact_matches:
            result.impact = "HIGH"
        elif pos_count + neg_count > 0:
            result.impact = "MEDIUM"
        else:
            result.impact = "LOW"

        # Extract company names (basic — looks for NSE-style symbols)
        symbols = re.findall(r'\b([A-Z]{2,15})\b', text)
        result.companies_mentioned = [
            s for s in symbols
            if len(s) >= 3 and s not in {"THE", "AND", "FOR", "WITH", "BSE", "NSE", "SEBI", "RBI"}
        ][:5]

        return result

    def analyze_batch(
        self, texts: list[str], symbol: str = ""
    ) -> AggregateSentiment:
        """Analyze multiple texts and produce aggregate sentiment for a stock."""
        agg = AggregateSentiment(symbol=symbol)

        if not texts:
            return agg

        for text in texts:
            result = self.analyze_text(text)

            if result.sentiment == "POSITIVE":
                agg.num_positive += 1
            elif result.sentiment == "NEGATIVE":
                agg.num_negative += 1
            else:
                agg.num_neutral += 1

            if result.impact == "HIGH":
                agg.high_impact_events.append({
                    "text": text[:200],
                    "sentiment": result.sentiment,
                    "keywords": result.keywords_matched,
                })

        # Compute aggregate score (0-100)
        total = agg.num_positive + agg.num_negative + agg.num_neutral
        if total > 0:
            # Weighted: positive pushes up, negative pushes down
            agg.score = round(
                50 + 50 * (agg.num_positive - agg.num_negative) / total, 1
            )
            agg.score = max(0, min(100, agg.score))

        agg.evidence = [
            {
                "factor": "News Sentiment",
                "value": f"{agg.score:.0f}/100",
                "detail": f"{agg.num_positive} positive, {agg.num_negative} negative, "
                          f"{agg.num_neutral} neutral out of {total} items",
                "sentiment": "positive" if agg.score > 60 else "negative" if agg.score < 40 else "neutral",
            }
        ]

        return agg
