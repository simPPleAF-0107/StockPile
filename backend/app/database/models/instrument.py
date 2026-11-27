"""
ArthNex AI — Instrument & Exchange Listing Models
"""
from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    Enum as SAEnum,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, BigIntPrimaryKeyMixin, TimestampMixin

import enum


class Exchange(str, enum.Enum):
    NSE = "NSE"
    BSE = "BSE"


class MarketCapCategory(str, enum.Enum):
    LARGE = "LARGE"
    MID = "MID"
    SMALL = "SMALL"
    MICRO = "MICRO"


class Instrument(BigIntPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "instruments"

    isin: Mapped[str] = mapped_column(
        String(12), unique=True, nullable=False, index=True
    )
    company_name: Mapped[str] = mapped_column(String(256), nullable=False)
    sector: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    industry: Mapped[str | None] = mapped_column(String(128), nullable=True)
    market_cap_category: Mapped[str | None] = mapped_column(
        SAEnum(MarketCapCategory, name="market_cap_category_enum", create_constraint=False),
        nullable=True,
        index=True,
    )
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")

    # ── Relationships ───────────────────────────────────────
    listings = relationship(
        "ExchangeListing", back_populates="instrument", lazy="selectin", cascade="all, delete-orphan"
    )
    market_prices = relationship("MarketPrice", back_populates="instrument", lazy="noload")
    fundamentals = relationship("Fundamental", back_populates="instrument", lazy="noload")
    technical_signals = relationship("TechnicalSignal", back_populates="instrument", lazy="noload")

    def __repr__(self) -> str:
        return f"<Instrument id={self.id} isin={self.isin!r} name={self.company_name!r}>"


class ExchangeListing(BigIntPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "exchange_listings"
    __table_args__ = (
        UniqueConstraint("instrument_id", "exchange", name="uq_instrument_exchange"),
        Index("ix_exchange_symbol", "exchange", "symbol"),
    )

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    exchange: Mapped[str] = mapped_column(
        SAEnum(Exchange, name="exchange_enum", create_constraint=False), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    exchange_token: Mapped[str | None] = mapped_column(String(32), nullable=True)
    segment: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True)

    # ── Relationships ───────────────────────────────────────
    instrument = relationship("Instrument", back_populates="listings")

    def __repr__(self) -> str:
        return (
            f"<ExchangeListing instrument_id={self.instrument_id} "
            f"exchange={self.exchange!r} symbol={self.symbol!r}>"
        )
