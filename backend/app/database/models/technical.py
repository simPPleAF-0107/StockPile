"""
ArthNex AI — Technical Signal ORM Model
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import BigInteger, Date, ForeignKey, Index, Numeric
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, BigIntPrimaryKeyMixin


class TechnicalSignal(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "technical_signals"
    __table_args__ = (
        Index("ix_technical_signals_instrument_date", "instrument_id", "trading_date", unique=True),
    )

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    trading_date: Mapped[date] = mapped_column(Date, nullable=False)

    # ── RSI ──────────────────────────────────────────────────
    rsi_14: Mapped[float | None] = mapped_column(Numeric(8, 4), nullable=True)

    # ── MACD ─────────────────────────────────────────────────
    macd: Mapped[float | None] = mapped_column(Numeric(12, 6), nullable=True)
    macd_signal: Mapped[float | None] = mapped_column(Numeric(12, 6), nullable=True)
    macd_histogram: Mapped[float | None] = mapped_column(Numeric(12, 6), nullable=True)

    # ── Moving Averages ──────────────────────────────────────
    sma_20: Mapped[float | None] = mapped_column(Numeric(16, 4), nullable=True)
    sma_50: Mapped[float | None] = mapped_column(Numeric(16, 4), nullable=True)
    sma_200: Mapped[float | None] = mapped_column(Numeric(16, 4), nullable=True)
    ema_9: Mapped[float | None] = mapped_column(Numeric(16, 4), nullable=True)
    ema_21: Mapped[float | None] = mapped_column(Numeric(16, 4), nullable=True)

    # ── Bollinger Bands ──────────────────────────────────────
    bollinger_upper: Mapped[float | None] = mapped_column(Numeric(16, 4), nullable=True)
    bollinger_middle: Mapped[float | None] = mapped_column(Numeric(16, 4), nullable=True)
    bollinger_lower: Mapped[float | None] = mapped_column(Numeric(16, 4), nullable=True)

    # ── Volatility & Trend ───────────────────────────────────
    atr_14: Mapped[float | None] = mapped_column(Numeric(16, 4), nullable=True)
    adx_14: Mapped[float | None] = mapped_column(Numeric(8, 4), nullable=True)

    # ── Volume & Relative Strength ───────────────────────────
    relative_volume_20d: Mapped[float | None] = mapped_column(Numeric(10, 4), nullable=True)
    relative_strength_nifty_20d: Mapped[float | None] = mapped_column(Numeric(10, 4), nullable=True)
    vwap: Mapped[float | None] = mapped_column(Numeric(16, 4), nullable=True)
    obv: Mapped[float | None] = mapped_column(Numeric(20, 2), nullable=True)

    # ── Relationships ───────────────────────────────────────
    instrument = relationship("Instrument", back_populates="technical_signals")

    def __repr__(self) -> str:
        return (
            f"<TechnicalSignal instrument_id={self.instrument_id} "
            f"date={self.trading_date} rsi={self.rsi_14}>"
        )
