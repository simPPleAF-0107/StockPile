"""
ArthNex AI — Portfolio, Holding & Snapshot ORM Models
"""
from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    func,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, BigIntPrimaryKeyMixin, TimestampMixin, UUIDPrimaryKeyMixin


class TradingMode(str, enum.Enum):
    PAPER = "PAPER"
    LIVE = "LIVE"


class Portfolio(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "portfolios"
    __table_args__ = (
        Index("ix_portfolios_user_id", "user_id"),
        CheckConstraint("cash_balance >= 0", name="ck_portfolios_cash_balance_nonneg"),
        CheckConstraint("initial_capital > 0", name="ck_portfolios_initial_capital_pos"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    initial_capital: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    cash_balance: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    realized_pnl: Mapped[Decimal] = mapped_column(
        Numeric(20, 2), nullable=False, default=Decimal("0.00"), server_default="0"
    )
    trading_mode: Mapped[str] = mapped_column(
        SAEnum(TradingMode, name="trading_mode_enum", create_constraint=False),
        default=TradingMode.PAPER,
    )

    # ── Relationships ───────────────────────────────────────
    user = relationship("User", back_populates="portfolios")
    holdings = relationship("Holding", back_populates="portfolio", lazy="selectin", cascade="all, delete-orphan")
    snapshots = relationship("PortfolioSnapshot", back_populates="portfolio", lazy="noload")
    trade_proposals = relationship("TradeProposal", back_populates="portfolio", lazy="noload")

    def __repr__(self) -> str:
        return f"<Portfolio id={self.id!s} name={self.name!r} cash={self.cash_balance}>"


class Holding(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "holdings"
    __table_args__ = (
        Index("ix_holdings_portfolio_instrument", "portfolio_id", "instrument_id", unique=True),
        CheckConstraint("quantity > 0", name="ck_holdings_quantity_pos"),
    )

    portfolio_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False
    )
    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    average_price: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    cost_basis: Mapped[Decimal] = mapped_column(
        Numeric(20, 2), nullable=False, default=Decimal("0.00"), server_default="0"
    )
    current_value: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    unrealized_pnl: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # ── Relationships ───────────────────────────────────────
    portfolio = relationship("Portfolio", back_populates="holdings")

    def __repr__(self) -> str:
        return (
            f"<Holding portfolio={self.portfolio_id!s} "
            f"instrument={self.instrument_id} qty={self.quantity}>"
        )


class PortfolioSnapshot(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "portfolio_snapshots"
    __table_args__ = (
        Index("ix_portfolio_snapshots_portfolio_date", "portfolio_id", "snapshot_date", unique=True),
    )

    portfolio_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False
    )
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False)
    total_value: Mapped[float] = mapped_column(Numeric(20, 2), nullable=False)
    cash: Mapped[float] = mapped_column(Numeric(20, 2), nullable=False)
    invested: Mapped[float] = mapped_column(Numeric(20, 2), nullable=False)
    unrealized_pnl: Mapped[float | None] = mapped_column(Numeric(20, 2), nullable=True)
    realized_pnl: Mapped[float | None] = mapped_column(Numeric(20, 2), nullable=True)
    benchmark_value: Mapped[float | None] = mapped_column(Numeric(20, 2), nullable=True)

    # ── Relationships ───────────────────────────────────────
    portfolio = relationship("Portfolio", back_populates="snapshots")

    def __repr__(self) -> str:
        return (
            f"<PortfolioSnapshot portfolio={self.portfolio_id!s} "
            f"date={self.snapshot_date} value={self.total_value}>"
        )
