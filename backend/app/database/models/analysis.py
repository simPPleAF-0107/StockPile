"""
ArthNex AI — Stock Analysis & News Event ORM Models
"""
from __future__ import annotations

import enum
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    func,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, BigIntPrimaryKeyMixin


class Decision(str, enum.Enum):
    STRONG_BUY = "STRONG_BUY"
    BUY = "BUY"
    HOLD = "HOLD"
    WATCH = "WATCH"
    AVOID = "AVOID"
    SELL = "SELL"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class StockAnalysis(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "stock_analyses"
    __table_args__ = (
        Index("ix_stock_analyses_instrument_date", "instrument_id", "analysis_date", unique=True),
    )

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    analysis_date: Mapped[date] = mapped_column(Date, nullable=False)

    # ── Scores ──────────────────────────────────────────────
    fundamental_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    technical_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    ml_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    sentiment_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    composite_score: Mapped[float | None] = mapped_column(Float, nullable=True)

    decision: Mapped[str | None] = mapped_column(
        SAEnum(Decision, name="decision_enum", create_constraint=False), nullable=True
    )
    data_quality: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    evidence: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    def __repr__(self) -> str:
        return (
            f"<StockAnalysis instrument_id={self.instrument_id} "
            f"date={self.analysis_date} decision={self.decision!r}>"
        )


class NewsEvent(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "news_events"
    __table_args__ = (
        Index("ix_news_events_instrument", "instrument_id"),
        Index("ix_news_events_published", "published_at"),
    )

    instrument_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True
    )
    headline: Mapped[str] = mapped_column(String(512), nullable=False)
    source: Mapped[str | None] = mapped_column(String(128), nullable=True)
    url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    sentiment: Mapped[float | None] = mapped_column(Float, nullable=True)
    impact: Mapped[str | None] = mapped_column(String(32), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        return f"<NewsEvent id={self.id} headline={self.headline[:50]!r}>"
