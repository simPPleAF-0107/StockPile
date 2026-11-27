"""
ArthNex AI — Market Data ORM Models (MarketPrice, DailyReturn, MarketIndex)
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, BigIntPrimaryKeyMixin


class MarketPrice(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "market_prices"
    __table_args__ = (
        Index("ix_market_prices_instrument_date", "instrument_id", "trading_date", unique=True),
        Index("ix_market_prices_date", "trading_date"),
    )

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    trading_date: Mapped[date] = mapped_column(Date, nullable=False)
    open: Mapped[float] = mapped_column(Numeric(16, 4), nullable=False)
    high: Mapped[float] = mapped_column(Numeric(16, 4), nullable=False)
    low: Mapped[float] = mapped_column(Numeric(16, 4), nullable=False)
    close: Mapped[float] = mapped_column(Numeric(16, 4), nullable=False)
    volume: Mapped[int] = mapped_column(BigInteger, nullable=False)
    adjusted_close: Mapped[float | None] = mapped_column(Numeric(16, 4), nullable=True)
    source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    retrieved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Relationships ───────────────────────────────────────
    instrument = relationship("Instrument", back_populates="market_prices")

    def __repr__(self) -> str:
        return (
            f"<MarketPrice instrument_id={self.instrument_id} "
            f"date={self.trading_date} close={self.close}>"
        )


class DailyReturn(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "daily_returns"
    __table_args__ = (
        Index("ix_daily_returns_instrument_date", "instrument_id", "date", unique=True),
    )

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    return_1d: Mapped[float | None] = mapped_column(Numeric(12, 6), nullable=True)
    return_5d: Mapped[float | None] = mapped_column(Numeric(12, 6), nullable=True)
    return_20d: Mapped[float | None] = mapped_column(Numeric(12, 6), nullable=True)
    return_60d: Mapped[float | None] = mapped_column(Numeric(12, 6), nullable=True)

    def __repr__(self) -> str:
        return (
            f"<DailyReturn instrument_id={self.instrument_id} "
            f"date={self.date} 1d={self.return_1d}>"
        )


class MarketIndex(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "market_indices"
    __table_args__ = (
        Index("ix_market_indices_name_date", "name", "date", unique=True),
    )

    name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    open: Mapped[float] = mapped_column(Numeric(16, 4), nullable=False)
    high: Mapped[float] = mapped_column(Numeric(16, 4), nullable=False)
    low: Mapped[float] = mapped_column(Numeric(16, 4), nullable=False)
    close: Mapped[float] = mapped_column(Numeric(16, 4), nullable=False)
    volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    def __repr__(self) -> str:
        return f"<MarketIndex name={self.name!r} date={self.date} close={self.close}>"
