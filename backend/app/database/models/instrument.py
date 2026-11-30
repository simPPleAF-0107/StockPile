"""
ArthNex AI — Instrument & Exchange Listing Models
"""
from __future__ import annotations

import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    column,
    func,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, BigIntPrimaryKeyMixin, TimestampMixin


class Exchange(str, enum.Enum):
    NSE = "NSE"
    BSE = "BSE"


class MarketCapCategory(str, enum.Enum):
    LARGE = "LARGE"
    MID = "MID"
    SMALL = "SMALL"
    MICRO = "MICRO"


class ListingStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    DELISTED = "DELISTED"
    SUSPENDED = "SUSPENDED"
    MERGED = "MERGED"


class Instrument(BigIntPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "instruments"
    __table_args__ = (
        Index("ix_instruments_listing_status", "listing_status"),
        CheckConstraint(
            "delisted_date IS NULL OR listed_date IS NULL OR delisted_date >= listed_date",
            name="ck_instruments_delisted_after_listed",
        ),
    )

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
    listing_status: Mapped[ListingStatus] = mapped_column(
        SAEnum(ListingStatus, name="listing_status_enum", create_constraint=False),
        nullable=False,
        default=ListingStatus.ACTIVE,
        server_default="ACTIVE",
    )
    listed_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    delisted_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    # ── Relationships ───────────────────────────────────────
    listings = relationship(
        "ExchangeListing", back_populates="instrument", lazy="selectin", cascade="all, delete-orphan"
    )
    market_prices = relationship("MarketPrice", back_populates="instrument", lazy="noload")
    fundamentals = relationship("Fundamental", back_populates="instrument", lazy="noload")
    technical_signals = relationship("TechnicalSignal", back_populates="instrument", lazy="noload")
    index_constituents = relationship(
        "IndexConstituent", back_populates="instrument", lazy="noload", cascade="all, delete-orphan"
    )
    corporate_actions = relationship(
        "CorporateAction", back_populates="instrument", lazy="noload", cascade="all, delete-orphan"
    )
    market_cap_history = relationship(
        "MarketCapHistory", back_populates="instrument", lazy="noload", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Instrument id={self.id} isin={self.isin!r} name={self.company_name!r}>"


class IndexConstituent(BigIntPrimaryKeyMixin, Base):
    """Point-in-time index constituent interval with half-open semantics `[effective_from, effective_to)`."""

    __tablename__ = "index_constituents"
    __table_args__ = (
        Index(
            "ix_index_constituents_lookup",
            "index_name",
            "effective_from",
            "effective_to",
        ),
        Index("ix_index_constituents_instrument", "instrument_id"),
        CheckConstraint(
            "effective_to IS NULL OR effective_to > effective_from",
            name="ck_index_constituents_valid_interval",
        ),
        CheckConstraint(
            "weight IS NULL OR (weight >= 0 AND weight <= 100)",
            name="ck_index_constituents_weight_range",
        ),
        CheckConstraint(
            "provenance_tier IN ('synthetic', 'local_unverified', 'official_feed')",
            name="ck_index_constituents_provenance_tier",
        ),
        CheckConstraint(
            "NOT (is_synthetic AND is_official_feed)",
            name="ck_index_constituents_no_synthetic_official",
        ),
        CheckConstraint(
            "(is_synthetic = (provenance_tier = 'synthetic')) "
            "AND (is_official_feed = (provenance_tier = 'official_feed'))",
            name="ck_index_constituents_tier_flags_consistent",
        ),
        ExcludeConstraint(
            (column("index_name"), "="),
            (column("instrument_id"), "="),
            (func.daterange(column("effective_from"), column("effective_to"), "[)"), "&&"),
            name="excl_index_constituents_no_overlap",
            using="gist",
        ),
    )

    index_name: Mapped[str] = mapped_column(String(64), nullable=False)
    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    weight: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    provenance_tier: Mapped[str] = mapped_column(
        String(24), nullable=False, default="local_unverified", server_default="local_unverified"
    )
    is_official_feed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    instrument = relationship("Instrument", back_populates="index_constituents")

    def __repr__(self) -> str:
        return (
            f"<IndexConstituent index={self.index_name!r} instrument_id={self.instrument_id} "
            f"[{self.effective_from}, {self.effective_to})>"
        )


class ExchangeListing(BigIntPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "exchange_listings"
    __table_args__ = (
        UniqueConstraint("instrument_id", "exchange", name="uq_instrument_exchange"),
        Index("ix_exchange_symbol", "exchange", "symbol", unique=True),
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
